// Доклад майора: сервер отдаёт простой текст с отступами, здесь он становится вёрсткой.
// Отступ строки — уровень вложенности, «Заголовок:» — подзаголовок,
// «ИТОГ:» — плашка с цветом оценки, «Вывод:» / «Заключение:» — выделенный абзац.

const VERDICT: [RegExp, string][] = [
  [/критично/i, "bad"],
  [/требует внимания/i, "warn"],
  [/штатно/i, "ok"],
];

function verdictClass(text: string) {
  return VERDICT.find(([re]) => re.test(text))?.[1] ?? "ok";
}

type Line = { level: number; text: string };

function parse(text: string): Line[][] {
  // блоки — по пустым строкам
  const blocks: Line[][] = [[]];
  for (const raw of text.replace(/\r/g, "").split("\n")) {
    if (!raw.trim()) {
      if (blocks[blocks.length - 1].length) blocks.push([]);
      continue;
    }
    const spaces = raw.length - raw.trimStart().length;
    blocks[blocks.length - 1].push({ level: Math.min(Math.floor(spaces / 2), 4), text: raw.trim() });
  }
  return blocks.filter((b) => b.length);
}

function LineView({ line, first }: { line: Line; first: boolean }) {
  const t = line.text;
  const section = /^─+\s*(.+?)\s*─+$/.exec(t);
  if (section) return <h3 className="report__section">{section[1]}</h3>;

  const verdict = /^ИТОГ:\s*(.+?)\.?$/.exec(t);
  if (verdict)
    return (
      <p className={`report__verdict report__verdict--${verdictClass(verdict[1])}`}>
        Итог: <b>{verdict[1]}</b>
      </p>
    );

  const concl = /^(Вывод|Заключение):\s*(.*)$/.exec(t);
  if (concl)
    return (
      <p className="report__concl">
        <b>{concl[1]}:</b> {concl[2]}
      </p>
    );

  // «Где застряло:», «Хронология (…):» — короткая строка без отступа, заканчивается двоеточием
  if (line.level === 0 && t.endsWith(":") && t.length <= 80 && !first)
    return <h4 className="report__head">{t.slice(0, -1)}</h4>;

  const cls = `report__line${line.level ? ` report__line--l${line.level}` : ""}${first ? " report__lead" : ""}`;
  return <p className={cls}>{t}</p>;
}

export default function Report({ text }: { text: string }) {
  const blocks = parse(text);
  return (
    <div className="report">
      {blocks.map((b, i) => (
        <div className="report__block" key={i}>
          {b.map((ln, j) => (
            <LineView key={j} line={ln} first={i === 0 && j === 0} />
          ))}
        </div>
      ))}
    </div>
  );
}
