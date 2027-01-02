import { memo } from 'react'

// Each line is a separate contour. The lighter centre keeps the heading clear at narrow widths.
export const Artwork = memo(function Artwork() {
  return (
    <div className="artwork" aria-hidden="true">
      <svg
        className="waves"
        width="1180"
        height="254"
        viewBox="0 0 1180 254"
        preserveAspectRatio="none"
        fill="none"
      >
        <defs>
          <linearGradient id="wave">
            <stop stopColor="#15baa6" />
            <stop offset=".18" stopColor="#3ec5be" />
            <stop offset=".44" stopColor="#78d3cd" stopOpacity=".15" />
            <stop offset=".6" stopColor="#80ddd4" stopOpacity=".16" />
            <stop offset=".86" stopColor="#17bba8" />
            <stop offset="1" stopColor="#2cb2b8" />
          </linearGradient>
          <linearGradient id="secondary">
            <stop stopColor="#45b7d4" stopOpacity=".36" />
            <stop offset=".4" stopColor="#509fc0" stopOpacity="0" />
            <stop offset=".62" stopColor="#2ce4c5" stopOpacity="0" />
            <stop offset="1" stopColor="#43d0b1" stopOpacity=".58" />
          </linearGradient>
        </defs>
        {Array.from({ length: 34 }, (_, i) => {
          const t = i / 33
          return (
            <path
              key={i}
              stroke="url(#wave)"
              strokeWidth=".85"
              strokeOpacity={0.58 - 0.36 * t}
              d={`M-15 ${112 + 95 * t} C ${54 + 92 * t} ${136 + 75 * t} ${112 + 42 * t} ${12 + 150 * t} ${211 + 85 * t} ${91 + 84 * t} S 430 ${195 - 143 * t} 590 132 S 812 ${195 + 34 * t} ${924 + 42 * t} ${94 + 65 * t} S 1095 ${28 + 136 * t} 1195 ${94 + 95 * t}`}
            />
          )
        })}
        {Array.from({ length: 23 }, (_, i) => {
          const t = i / 22
          return (
            <path
              key={i}
              stroke="url(#secondary)"
              strokeWidth=".7"
              d={`M-10 ${41 + 77 * t} C ${113 + 65 * t} ${68 - 46 * t} 150 ${256 + 21 * t} 404 ${135 + 30 * t} C 610 103 742 ${85 + 92 * t} 897 ${150 - 53 * t} S ${1100 - 24 * t} ${207 - 64 * t} 1190 ${61 + 93 * t}`}
            />
          )
        })}
        {[
          [80, 98],
          [170, 75],
          [224, 144],
          [292, 127],
          [395, 108],
          [775, 143],
          [858, 125],
          [943, 83],
          [1038, 117],
          [1127, 70],
        ].map(([x, y], i) => (
          <g key={i}>
            <circle cx={x} cy={y} r={i % 3 === 0 ? 6 : 4} fill="#48caba" opacity=".14" />
            <circle cx={x} cy={y} r={i % 3 === 0 ? 2.8 : 1.9} fill="#26b7a5" opacity=".72" />
          </g>
        ))}
      </svg>
      <svg width="142" height="132" viewBox="0 0 142 132" className="crystal" fill="none">
        <defs>
          <linearGradient id="layer" x1="0" x2="1" y1=".24" y2=".75">
            <stop stopColor="#9bede6" />
            <stop offset=".28" stopColor="#39c9b8" />
            <stop offset=".58" stopColor="#06a599" />
            <stop offset="1" stopColor="#067770" />
          </linearGradient>
          <linearGradient id="rim">
            <stop stopColor="#13b8a8" />
            <stop offset=".48" stopColor="#037069" />
            <stop offset=".51" stopColor="#028a80" />
            <stop offset="1" stopColor="#3ed3bc" />
          </linearGradient>
          <linearGradient id="glass" x1=".2" y1="0" x2=".8" y2="1">
            <stop stopColor="#e2fffd" />
            <stop offset=".4" stopColor="#87f3de" />
            <stop offset="1" stopColor="#19c2b1" />
          </linearGradient>
          <path
            id="tile"
            d="M22 39 Q15 35 22 31 L64 9 Q71 5 78 9 L120 31 Q127 35 120 39 L78 61 Q71 65 64 61Z"
          />
          <path
            id="edge"
            d="M18.5 35 V41 Q18.5 43 23 46 L64 68 Q71 72 78 68 L119 46 Q123.5 43 123.5 41V35Z"
          />
        </defs>
        {[47, 24, 1].map((y, i) => (
          <g key={i} transform={'translate(0 ' + y + ')'}>
            <use href="#edge" fill="url(#rim)" opacity={1 - i * 0.17} />
            <use
              href="#tile"
              fill={i === 2 ? 'url(#glass)' : 'url(#layer)'}
              stroke={i === 2 ? '#55dfcf' : '#b4fff5'}
              strokeWidth="1.3"
              opacity={i === 1 ? 0.93 : 1}
            />
            <use
              href="#tile"
              fill="none"
              stroke="#fff"
              strokeWidth="1.3"
              opacity=".63"
              transform="translate(4 2) scale(.945)"
            />
          </g>
        ))}
        <path d="M34 36 66 19Q71 16 76 19L108 36 76 53Q71 56 66 53Z" fill="#fff" opacity=".2" />
        <path
          d="M72 21C74 31 77 33 88 36C77 39 74 41 72 51C69 41 66 39 55 36C66 33 69 31 72 21"
          fill="white"
        />
        <path
          d="M119 6Q120 14 128 15Q120 16 119 24Q118 16 110 15Q118 14 119 6M13 68Q14 74 20 75Q14 76 13 82Q12 76 6 75Q12 74 13 68"
          fill="#22b6a7"
        />
      </svg>
    </div>
  )
})
