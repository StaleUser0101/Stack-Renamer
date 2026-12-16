<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">
  <title>Stack Renamer</title>
  <defs>
    <linearGradient id="sheet" x2="1" y2="1">
      <stop stop-color="{{ icon_main_end }}"/>
      <stop offset="1" stop-color="{{ icon_main }}"/>
    </linearGradient>
  </defs>
  <g stroke="{{ icon_shadow }}" stroke-width="6">
    <rect x="20" y="10" width="160" height="180" rx="32" fill="{{ icon_edge }}"/>
    <rect x="37" y="26" width="162" height="184" rx="32" fill="url(#sheet)"/>
  </g>
  <g stroke="{{ icon_ink }}" stroke-width="12" stroke-linejoin="round">
    <path d="M56 79Q56 46 89 46H178L230 98V211Q230 243 198 243H88Q56 243 56 211Z" fill="{{ icon_paper }}"/>
    <path d="M178 46V84Q178 98 192 98H230Z" fill="{{ icon_main_end }}"/>
    <path d="M87 84H153M87 114H171M87 143H188" stroke-width="15" stroke-linecap="round"/>
  </g>
  <path d="M84 213Q110 183 145 185H183L173 174Q168 168 174 163Q179 159 185 164L204 183Q210 189 204 195L184 215Q178 221 172 215Q168 210 173 204L182 195H145Q114 194 88 218Q80 223 84 213Z"
        fill="{{ icon_main }}" stroke="{{ icon_ink }}" stroke-width="4" stroke-linejoin="round"/>
</svg>
