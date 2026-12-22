"""Слой stg для логов CRM: типизированные события + статус/путь объекта по гуиду.
Загрузка идемпотентна: за период данные в stg удаляются и вставляются заново.
Перенесено из agent/stg_crm.py. Дополнено: src_row (порядок строк в файле — порядок этапов
при одинаковом времени сеанса), индекс по дню события, строгий разбор даты сеанса.
"""

from datetime import date, timedelta

from sqlalchemy import text

# ------------------------------------------------------------
# DDL: идемпотентный, можно звать при каждой загрузке
# ------------------------------------------------------------
STG_DDL = r"""
create schema if not exists stg;

-- Номер строки в файле: у старых дней пустой, заполнится при перезагрузке дня
do $raw$ begin
    if to_regclass('raw.crm_logs_raw') is not null then
        alter table raw.crm_logs_raw add column if not exists "src_row" bigint;
    end if;
end $raw$;

create or replace function stg.safe_uuid(t text) returns uuid
language plpgsql immutable as $fn$ begin
    return nullif(upper(trim(t)), '00000000-0000-0000-0000-000000000000')::uuid;
exception when invalid_text_representation then
    return null;
end $fn$;

create table if not exists stg.crm_log_events (
    event_id         bigint generated always as identity primary key,
    ingest_date      date        not null,
    session_ts       timestamp,
    guid_crm         uuid,
    guid_requested   uuid,
    guid_new         uuid,
    object_type      text,
    event_type       text,
    severity         text        not null,
    place            text,
    additional_param text,
    message          text,
    missing_field    text,
    loaded_at        timestamptz not null default now()
);
alter table stg.crm_log_events add column if not exists src_row bigint;

create index if not exists ix_stg_events_guid     on stg.crm_log_events (guid_crm);
create index if not exists ix_stg_events_guid_req on stg.crm_log_events (guid_requested);
create index if not exists ix_stg_events_guid_new on stg.crm_log_events (guid_new);
create index if not exists ix_stg_events_period   on stg.crm_log_events (ingest_date, session_ts);
-- День события — единый период всех отчётов (common.EVENT_DAY)
create index if not exists ix_stg_events_day
    on stg.crm_log_events ((coalesce(session_ts::date, ingest_date)));

drop function if exists stg.get_object_status(text);
drop function if exists stg.get_object_status_by_any_guid(text);
drop view if exists stg.v_crm_object_status;
create view stg.v_crm_object_status as
with agg as (
    select
        e.guid_crm                                      as guid,
        max(e.object_type)                              as object_type,
        max(e.guid_new::text)::uuid                     as new_guid,
        min(e.session_ts)                               as first_seen,
        max(e.session_ts)                               as last_seen,
        count(*)                                        as events_total,
        count(*) filter (where e.severity = 'error')    as errors_cnt,
        count(*) filter (where e.severity = 'warning')  as warnings_cnt,
        bool_or(e.severity = 'error')                   as has_error,
        bool_or(e.severity = 'warning')                 as has_warning,
        jsonb_agg(distinct e.missing_field)
            filter (where e.missing_field is not null)  as missing_fields,
        string_agg(distinct e.message, ' | ')
            filter (where e.severity = 'error')         as error_text
    from stg.crm_log_events e
    where e.guid_crm is not null
    group by e.guid_crm
),
last_ev as (
    select distinct on (guid_crm)
        guid_crm, severity as last_severity,
        event_type as last_event, session_ts as last_ts
    from stg.crm_log_events
    where guid_crm is not null
    order by guid_crm, session_ts desc nulls last, event_id desc
)
select
    a.guid,
    a.object_type,
    a.new_guid,
    case when a.has_error   then 'Ошибка'
         when a.has_warning then 'Предупреждение'
         else 'Успешно' end                                   as status,
    case
        when a.has_error   then 'Загрузка не выполнена: ' || coalesce(a.error_text, 'без описания')
        when a.has_warning then 'Загружено с замечаниями'
        else 'Загружено успешно' ||
             coalesce(', guid: ' || a.new_guid::text, ', guid не назначен')
    end                                                       as status_message,
    a.has_error and coalesce(l.last_severity <> 'error', true) as resolved,
    l.last_event,
    l.last_ts,
    a.first_seen,
    a.last_seen,
    a.events_total,
    a.errors_cnt,
    a.warnings_cnt,
    coalesce(a.missing_fields, '[]'::jsonb)                   as missing_fields,
    coalesce(a.error_text, '')                                as error_messages,
    (
        select jsonb_agg(jsonb_build_object(
                   't',       e2.session_ts,
                   'event',   e2.event_type,
                   'severity',e2.severity,
                   'place',   e2.place,
                   'message', e2.message,
                   'field',   e2.missing_field,
                   'param',   e2.additional_param
               ) order by e2.session_ts, e2.event_id)
        from stg.crm_log_events e2
        where e2.guid_crm = a.guid
    )                                                         as path
from agg a
left join last_ev l on l.guid_crm = a.guid;

create or replace function stg.get_object_status(p_guid text)
returns setof stg.v_crm_object_status
language sql stable as $fn$     select * from stg.v_crm_object_status where guid = p_guid::uuid
 $fn$;

create or replace function stg.get_object_status_by_any_guid(p_guid text)
returns setof stg.v_crm_object_status
language sql stable as $fn$     select v.* from stg.v_crm_object_status v
    where v.guid = p_guid::uuid
       or v.guid in (select e.guid_crm from stg.crm_log_events e
                     where e.guid_requested = p_guid::uuid)
 $fn$;
"""

# ------------------------------------------------------------
# raw -> stg за период [d1, d2)   (raw-строки: внутри regex!)
# ------------------------------------------------------------
INSERT_SQL = r"""
insert into stg.crm_log_events
    (ingest_date, session_ts, guid_crm, guid_requested, guid_new,
     object_type, event_type, severity, place, additional_param,
     message, missing_field, src_row)
select
    r."ingest_date",
    -- Строгие шаблоны: кривая дата даёт пустой session_ts (день события берётся
    -- из ingest_date), а не роняет всю пересборку
    coalesce(
        case when r."ДатаСеанса" ~ '^\s*\d{4}-\d{2}-\d{2}([ T]\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?)?\s*$'
             then trim(r."ДатаСеанса")::timestamp end,
        case when r."ДатаСеанса" ~ '^\s*\d{1,2}\.\d{1,2}\.\d{4}\s+\d{1,2}:\d{2}:\d{2}\s*$'
             then to_timestamp(trim(r."ДатаСеанса"), 'DD.MM.YYYY HH24:MI:SS')::timestamp end,
        case when r."ДатаСеанса" ~ '^\s*\d{1,2}\.\d{1,2}\.\d{4}\s+\d{1,2}:\d{2}\s*$'
             then to_timestamp(trim(r."ДатаСеанса"), 'DD.MM.YYYY HH24:MI')::timestamp end,
        case when r."ДатаСеанса" ~ '^\s*\d{1,2}\.\d{1,2}\.\d{4}\s*$'
             then to_timestamp(trim(r."ДатаСеанса"), 'DD.MM.YYYY')::timestamp end
    ),
    stg.safe_uuid(r."GuidCRM"),
    stg.safe_uuid(r."GuidCRMЗапрашиваемый"),
    stg.safe_uuid(r."GuidCRMNew"),
    nullif(trim(r."ВидОбъекта"), ''),
    nullif(trim(r."ТипСобытия"), ''),
    case trim(r."ТипСобытия")
        when 'Ошибка'         then 'error'
        when 'Предупреждение' then 'warning'
        else 'ok'
    end,
    nullif(trim(r."МестоВозникновения"), ''),
    nullif(trim(r."ДополнительныйПараметр"),
           '00000000-0000-0000-0000-000000000000'),
    nullif(trim(r."ТекстСообщения"), ''),
    substring(r."ТекстСообщения" from 'Не указано поле \[(.+?)\]'),
    r."src_row"
from raw.crm_logs_raw r
where r."ingest_date" >= :d1 and r."ingest_date" < :d2
"""

DELETE_SQL = r"""
delete from stg.crm_log_events
where ingest_date >= :d1 and ingest_date < :d2
"""


def ensure_stg(engine) -> None:
    with engine.begin() as conn:
        conn.execute(text(STG_DDL))
    print("stg-объекты готовы (таблица, индексы, view, функции)")


def rebuild_period(engine, d1: date, d2: date, ensure: bool = True) -> dict:
    """Пересобирает stg за период [d1, d2) в одной транзакции.
    ensure=False — DDL не выполнять (догрузка зовёт ensure_stg один раз на все дни)."""
    if ensure:
        ensure_stg(engine)
    with engine.begin() as conn:
        deleted = conn.execute(text(DELETE_SQL), {"d1": d1, "d2": d2}).rowcount
        inserted = conn.execute(text(INSERT_SQL), {"d1": d1, "d2": d2}).rowcount
    print(f"stg пересобран за {d1}..{d2}: удалено {deleted}, вставлено {inserted}")
    return {"deleted": deleted, "inserted": inserted}


def rebuild_day(engine, day: date) -> dict:
    return rebuild_period(engine, day, day + timedelta(days=1))


def rebuild_month(engine, year: int, month: int) -> dict:
    start = date(year, month, 1)
    end = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    return rebuild_period(engine, start, end)

