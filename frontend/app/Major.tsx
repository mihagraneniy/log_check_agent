// Товарищ Майор — наивный плакатный портрет. Настроение меняет брови, глаза и рот.
// error — что-то сломалось: глаза крестиками, злые брови
// phone — затребовал материалы: говорит по красному проводному телефону
// working — готовит ответ: надел очки и поднял папку с делом
export type Mood = "idle" | "thinking" | "working" | "phone" | "found" | "shrug" | "error";

const INK = "#161616";

const BROWS: Record<Mood, [string, string]> = {
  idle: ["M66 106 Q80 98 92 106", "M108 106 Q120 98 134 106"],
  thinking: ["M66 104 L92 108", "M108 108 L134 104"],
  working: ["M66 102 L92 106", "M108 106 L134 102"],
  phone: ["M66 104 Q80 96 92 104", "M108 100 Q122 92 134 102"],
  found: ["M66 108 Q80 104 92 108", "M108 100 Q122 90 134 100"],
  shrug: ["M66 108 Q78 100 92 100", "M108 100 Q122 100 134 108"],
  error: ["M64 98 L94 110", "M106 110 L136 98"],
};

const MOUTH: Record<Mood, string> = {
  idle: "M90 168 L110 168",
  thinking: "M92 169 Q100 165 108 169",
  working: "M92 169 Q100 166 108 169",
  phone: "M90 166 Q100 178 110 166 Q100 170 90 166 Z",
  found: "M88 166 Q100 176 114 164",
  shrug: "M88 170 Q94 164 100 170 Q106 176 112 170",
  error: "M84 171 L90 166 L96 172 L102 166 L108 172 L114 167",
};


// Усы одни на все настроения
const MUSTACHE = "M62 160 Q78 144 100 154 Q122 144 138 160 Q126 166 112 160 Q100 166 88 160 Q74 166 62 160 Z";

export default function Major({ mood = "idle" }: { mood?: Mood }) {
  const eyeDy = mood === "thinking" || mood === "working" ? 5 : 0;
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
        {mood === "working" && (
          <g className="major__glasses" fill="rgba(200,230,255,0.35)" strokeWidth={4}>
            <circle cx="80" cy="122" r="13" />
            <circle cx="120" cy="122" r="13" />
            <path d="M93 121 Q100 116 107 121 M67 120 L52 116 M133 120 L148 116" fill="none" />
            <path className="major__glint" d="M73 115 L78 112 M113 115 L118 112" stroke="#fff" strokeWidth={3} fill="none" />
          </g>
        )}
        </g>
        {/* нос-картошка */}
        <path d="M92 124 Q86 148 94 152 Q100 156 108 152 Q114 146 106 124" fill="#e08f74" />
        {/* усы */}
        <path d={MUSTACHE} fill="#3b2a1c" />
        <path
          className="major__mouth"
          d={MOUTH[mood]}
          fill={mood === "phone" ? "#7a2b22" : "none"}
          strokeWidth={4}
        />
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
        {mood === "phone" && (
          <g className="major__phone">
            {/* витой провод к аппарату */}
            <path
              className="major__cord"
              d="M40 176 q-8 6 0 10 q8 4 0 10 q-8 4 0 10 q8 4 0 10 q-6 4 -4 14"
              fill="none"
              stroke="#c8352b"
              strokeWidth={3}
            />
            <g className="major__handset">
              {/* рука */}
              <ellipse cx="34" cy="150" rx="13" ry="16" fill="#efb98f" />
              {/* трубка: наушник у уха, микрофон у рта */}
              <path
                d="M30 112 Q24 128 30 150 Q36 170 56 178 L64 168 Q48 160 44 146 Q40 130 46 118 Z"
                fill="#c8352b"
              />
              <ellipse cx="38" cy="116" rx="13" ry="9" fill="#c8352b" transform="rotate(-20 38 116)" />
              <ellipse cx="60" cy="174" rx="13" ry="9" fill="#c8352b" transform="rotate(35 60 174)" />
            </g>
            {/* звонок: дуги у трубки */}
            <path className="major__ring" d="M14 104 Q6 116 12 128 M8 96 Q-4 116 6 136" fill="none" strokeWidth={3} />
          </g>
        )}
        {mood === "working" && (
          <g className="major__folder">
            <path d="M40 186 L84 186 L92 178 L160 178 L160 230 L40 230 Z" fill="#d9b26a" />
            <path d="M40 194 L160 194" fill="none" strokeWidth={3} />
            <text x="100" y="218" textAnchor="middle" fontSize="18" fontWeight="700" fill={INK} stroke="none"
              fontFamily="var(--hand), sans-serif">ДЕЛО №</text>
            {/* руки держат папку */}
            <ellipse cx="40" cy="206" rx="11" ry="13" fill="#efb98f" />
            <ellipse cx="160" cy="206" rx="11" ry="13" fill="#efb98f" />
          </g>
        )}
      </g>
    </svg>
  );
}
