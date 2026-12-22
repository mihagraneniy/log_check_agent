"""Консольный чат: python -m log_check_agent [--diag] [--ask "вопрос"] [--check-llm]."""

import argparse
import logging
import sys

EXAMPLES = (
    "  • ошибки по контрагентам за сентябрь 2026",
    "  • сколько заявок создано по физлицам за октябрь 2026",
    "  • самые частые ошибки с 2026-09-01",
    "  • детали по объекту <guid>",
)


def check_llm():
    """Проверка, что модель за прокси отвечает и умеет вызывать инструменты."""
    from .llm import build_llm
    from .tools import TOOLS

    llm = build_llm()
    reply = llm.invoke("Ответь одним словом: работаешь?")
    print("Модель отвечает:", (reply.content or "").strip()[:200])
    reply = llm.bind_tools(list(TOOLS.values())).invoke(
        "Сводка по статусам контрагентов за 2026-09-15")
    if reply.tool_calls:
        print("Tool calling работает:", reply.tool_calls)
        return 0
    print("Tool calling НЕ работает: модель вернула текст вместо tool_calls.\n"
          "Агент будет работать на regex-фолбэке. Текст ответа:", (reply.content or "")[:500])
    return 1


def chat(agent):
    print(f"CRM CLI · режим вывода: {'диагностика' if agent.mode == 'diagnostic' else 'обычный'}")
    print("Команды: /diag — подробная диагностика; /normal — обычный вывод; "
          "/reset — забыть контекст; exit — выход.")
    print("Примеры запросов:", *EXAMPLES, sep="\n")
    print()
    while True:
        try:
            q = input("CRM> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nЗавершение работы.")
            break
        low = q.lower()
        if low in ("exit", "quit", "выход"):
            print("Завершение работы.")
            break
        if not q:
            continue
        if low in ("/diag", "/diagnostic", "/тех"):
            agent.mode = "diagnostic"
            print("Режим подробной диагностики включён.\n")
            continue
        if low in ("/normal", "/обычный", "/report"):
            agent.mode = "normal"
            print("Обычный режим отчётов включён.\n")
            continue
        if low in ("/reset", "/сброс"):
            agent.reset()
            print("Контекст диалога очищен.\n")
            continue
        print(f"\n{agent.ask(q)}\n")


def main(argv=None):
    p = argparse.ArgumentParser(description="Агент по логам и объектам CRM в DWH")
    p.add_argument("--diag", action="store_true", help="режим подробной диагностики")
    p.add_argument("--ask", metavar="ВОПРОС", help="задать один вопрос и выйти")
    p.add_argument("--check-llm", action="store_true",
                   help="проверить подключение к модели и поддержку tool calling")
    p.add_argument("-v", "--verbose", action="store_true", help="показывать вызовы инструментов")
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(message)s")
    # Не светим HTTP-логи клиента (в них хост прокси)
    logging.getLogger("httpx").setLevel(logging.WARNING)

    if args.check_llm:
        return check_llm()

    from .agent import CrmAgent
    agent = CrmAgent(mode="diagnostic" if args.diag else "normal")
    if args.ask:
        print(agent.ask(args.ask))
        return 0
    chat(agent)
    return 0


if __name__ == "__main__":
    sys.exit(main())
