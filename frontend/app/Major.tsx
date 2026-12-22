// Товарищ Майор — наивный плакатный портрет. Настроение меняет брови, глаза и рот.
// error — что-то сломалось: глаза крестиками, усы дыбом
export type Mood = "idle" | "thinking" | "found" | "shrug" | "error";

const INK = "#161616";

const BROWS: Record<Mood, [string, string]> = {
  idle: ["M66 106 Q80 98 92 106", "M108 106 Q120 98 134 106"],
  thinking: ["M66 104 L92 108", "M108 108 L134 104"],
  found: ["M66 108 Q80 104 92 108", "M108 100 Q122 90 134 100"],
  shrug: ["M66 108 Q78 100 92 100", "M108 100 Q122 100 134 108"],
  error: ["M64 98 L94 110", "M106 110 L136 98"],
};

const MOUTH: Record<Mood, string> = {
  idle: "M90 168 L110 168",
  thinking: "M92 169 Q100 165 108 169",
  found: "M88 166 Q100 176 114 164",
  shrug: "M88 170 Q94 164 100 170 Q106 176 112 170",
  error: "M84 171 L90 166 L96 172 L102 166 L108 172 L114 167",
};

// Усы: обычные и «дыбом»
const MUSTACHE = "M62 160 Q78 144 100 154 Q122 144 138 160 Q126 166 112 160 Q100 166 88 160 Q74 166 62 160 Z";
// Ярость: кончики чуть кверху, край лохматый, по высоте — как обычные усы
const MUSTACHE_UP =
  "M56 144 L62 150 L64 146 L70 152 L74 148 L80 153 L84 149 L90 154 L94 150 L100 155 L106 150 L110 154 " +
  "L116 149 L120 153 L126 148 L130 152 L136 146 L138 150 L144 144 L142 151 Q134 159 122 159 L118 162 " +
  "L114 158 L108 162 L104 158 L100 161 L96 158 L92 162 L86 158 L82 162 L78 159 Q66 159 58 151 Z";

export default function Major({ mood = "idle" }: { mood?: Mood }) {
  const eyeDy = mood === "thinking" ? 5 : 0;
  const [browL, browR] = BROWS[mood];

  return (
    <svg
      className={`major major--${mood}`}
      viewBox="0 0 200 230"
      role="img"
      aria-label="Товарищ майор"
      xmlns="http://www.w3.org/2000/svg"
    >
      <g stroke={INK} strokeWidth={5} strokeLinejoin="round" strokeLinecap="round">
        {/* китель */}
        <path d="M14 230 Q22 192 56 182 L144 182 Q180 192 188 230 Z" fill="#5d6b34" />
        <path d="M100 184 L84 230 M100 184 L116 230" fill="none" strokeWidth={4} />
        <path d="M30 196 L62 188 L66 200 L34 208 Z" fill="#e3b13c" />
        <path d="M170 196 L138 188 L134 200 L166 208 Z" fill="#e3b13c" />
        {/* шея */}
        <path d="M80 160 L80 186 Q100 194 120 186 L120 160 Z" fill="#e6ac84" />
        {/* уши */}
        <ellipse cx="47" cy="128" rx="10" ry="15" fill="#e6ac84" />
        <ellipse cx="153" cy="128" rx="10" ry="15" fill="#e6ac84" />
        {/* голова — чуть кривая, как от руки */}
        <path
          d="M52 112 Q50 74 100 72 Q152 72 150 116 Q152 164 118 178 Q100 184 82 178 Q48 164 52 112 Z"
          fill="#efb98f"
        />
        {/* румянец */}
        <circle cx="68" cy="146" r="9" fill="#e07b6a" stroke="none" opacity={0.55} />
        <circle cx="132" cy="146" r="9" fill="#e07b6a" stroke="none" opacity={0.55} />
        <g transform="translate(0 5)">
        {/* брови */}
        <path className="major__brow" d={browL} fill="none" strokeWidth={7} />
        <path className="major__brow" d={browR} fill="none" strokeWidth={7} />
        {/* глаза */}
        {mood === "error" ? (
          <g className="major__xeyes" fill="none" strokeWidth={5}>
            <path d="M73 115 L87 129 M87 115 L73 129" />
            <path d="M113 115 L127 129 M127 115 L113 129" />
          </g>
        ) : (
          <g className="major__eyes" fill={INK} stroke="none">
            <circle cx="80" cy={122 + eyeDy} r="5.5" />
            <circle cx="120" cy={122 + eyeDy} r="5.5" />
          </g>
        )}
        </g>
        {/* нос-картошка */}
        <path d="M92 124 Q86 148 94 152 Q100 156 108 152 Q114 146 106 124" fill="#e08f74" />
        {/* усы */}
        <path className={mood === "error" ? "major__mustache--up" : undefined}
          d={mood === "error" ? MUSTACHE_UP : MUSTACHE} fill="#3b2a1c" />
        <path d={MOUTH[mood]} fill="none" strokeWidth={4} />
        {/* фуражка */}
        <g transform="translate(0 -14)">
        <path d="M30 68 Q100 6 172 64 Q178 80 160 84 L42 84 Q24 80 30 68 Z" fill="#5d6b34" />
        <path d="M44 80 L156 80 L156 96 L44 96 Z" fill="#c8352b" />
        <path d="M46 96 Q100 116 154 96 L156 104 Q100 128 44 104 Z" fill={INK} />
        <path
          d="M100 42 L104 52 L115 52 L106 58 L110 69 L100 62 L90 69 L94 58 L85 52 L96 52 Z"
          fill="#e3b13c"
          strokeWidth={3}
        />
        </g>
      </g>
    </svg>
  );
}
