"""Подсчёт строк CSV: замечает строки, которые не попали в загрузку."""

from log_check_agent.etl.load_crm_logs import count_csv_rows


def test_count_csv_rows_understands_quotes(tmp_path):
    f = tmp_path / "log.csv"
    f.write_text(
        "\ufeffДатаСеанса;ТекстСообщения\n"
        '15.09.2026 10:00:00;"многострочное\nсообщение; с разделителем"\n'
        "\n"
        "15.09.2026 10:00:01;обычное\n",
        encoding="utf-8",
    )
    assert count_csv_rows([str(f), str(f)]) == 4
