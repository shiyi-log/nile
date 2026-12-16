<script setup lang="ts">
// 将同一组控制点逐行插值，形成透明水面上交叠的波纹。
function wave(index: number, back: boolean) {
  const t = index / 40
  return back
    ? `M-80 ${80 + t * 90} C240 ${215 - t * 80} 415 ${-30 + t * 80} 700 ${107 + t * 35} S1020 ${135 - t * 120} 1290 ${60 + t * 170} S1590 60 1800 160`
    : `M-60 ${105 + t * 60} C200 ${30 + t * 120} 340 ${180 - t * 130} 600 ${114 + t * 70} S915 ${230 - t * 180} 1170 ${85 - t * 30} S1520 ${215 + t * 70} 1780 ${98 - t * 70}`
}
const lines = Array.from({ length: 41 }, (_, i) => [wave(i, true), wave(i, false)])
</script>

<template>
  <div class="water" aria-hidden="true">
    <svg class="waves" viewBox="0 0 1600 260" preserveAspectRatio="none" fill="none">
      <defs>
        <linearGradient id="crest">
          <stop stop-color="#62acff" stop-opacity=".12"/>
          <stop offset=".25" stop-color="#478ffa" stop-opacity=".04"/>
          <stop offset=".53" stop-color="#34b7ff" stop-opacity=".23"/>
          <stop offset=".78" stop-color="#197bff" stop-opacity=".45"/>
          <stop offset="1" stop-color="#318dff" stop-opacity=".12"/>
        </linearGradient>
      </defs>
      <g stroke="url(#crest)" stroke-width=".85">
        <template v-for="([rear, front], i) in lines" :key="i">
          <path :d="rear" opacity=".46"/>
          <path :d="front" :opacity=".2 + i / 54"/>
        </template>
      </g>
    </svg>
    <svg class="glass" viewBox="0 0 500 204" fill="none">
      <defs>
        <linearGradient id="drop" x1=".27" y1=".08" x2=".69" y2=".98">
          <stop stop-color="#78eaff"/>
          <stop offset=".28" stop-color="#40b9ff"/>
          <stop offset=".64" stop-color="#1978ff"/>
          <stop offset=".9" stop-color="#0843ed"/>
          <stop offset="1" stop-color="#298fff"/>
        </linearGradient>
        <linearGradient id="glint" x1=".89" y1=".02" x2=".17" y2=".97">
          <stop stop-color="#fff" stop-opacity=".98"/>
          <stop offset=".45" stop-color="#cbfaff" stop-opacity=".5"/>
          <stop offset="1" stop-color="#35c4ff" stop-opacity=".05"/>
        </linearGradient>
        <linearGradient id="pool" x1=".1" y1=".2" x2=".62" y2="1">
          <stop stop-color="#09eaff" stop-opacity=".12"/>
          <stop offset=".55" stop-color="#7bf2ff" stop-opacity=".65"/>
          <stop offset="1" stop-color="#00aeff"/>
        </linearGradient>
        <radialGradient id="bottomLight" cx=".42" cy=".97" r=".65">
          <stop stop-color="#81fbff"/>
          <stop offset=".45" stop-color="#16cdff" stop-opacity=".9"/>
          <stop offset="1" stop-color="#1186ff" stop-opacity="0"/>
        </radialGradient>
        <radialGradient id="shine" cx=".33" cy=".25" r=".88">
          <stop stop-color="white" stop-opacity=".91"/>
          <stop offset=".32" stop-color="#6ee3ff" stop-opacity=".84"/>
          <stop offset=".75" stop-color="#2082fb"/>
          <stop offset="1" stop-color="#9bdeff" stop-opacity=".7"/>
        </radialGradient>
        <radialGradient id="ring">
          <stop stop-color="#088cff" stop-opacity=".53"/>
          <stop offset="1" stop-color="#2aabff" stop-opacity="0"/>
        </radialGradient>
        <path id="shape" d="M250 13C247 30 201 71 201 100a49 49 0 0 0 98 0c0-29-45-69-49-87Z"/>
        <clipPath id="inside"><use href="#shape"/></clipPath>
      </defs>
      <ellipse cx="250" cy="166" rx="117" ry="21" fill="url(#ring)"/>
      <g stroke-width="1.4">
        <ellipse cx="250" cy="166" rx="139" ry="24" stroke="#459efa" opacity=".18"/>
        <ellipse cx="250" cy="166" rx="112" ry="18" stroke="white" opacity=".75"/>
        <ellipse cx="250" cy="166" rx="94" ry="15" stroke="#268eff" opacity=".36"/>
        <ellipse cx="250" cy="166" rx="76" ry="12" stroke="#fff" opacity=".84"/>
        <ellipse cx="250" cy="166" rx="46" ry="7" stroke="#408aff" opacity=".48"/>
      </g>
      <use href="#shape" fill="url(#drop)"/>
      <g clip-path="url(#inside)">
        <path d="M214 137C264 144 309 96 251 14c79 62 81 119 19 147l-60-7Z" fill="#123fe1" opacity=".5"/>
        <path d="M207 108C201 83 244 36 250 14c6 22 28 46 19 67-9 22-36 2-62 27Z" fill="url(#glint)"/>
        <path d="M191 82Q208 78 248 99T311 73l-1 90-124-5Z" fill="#0454fb" opacity=".45"/>
        <path d="M194 94C226 141 261 79 304 99l1 62H195Z" fill="url(#pool)"/>
        <use href="#shape" fill="url(#bottomLight)"/>
        <path d="M195 96c37 42 75-17 108 3" stroke="#ecfdff" stroke-width="1.4" opacity=".85"/>
        <path d="M201 86c32-5 54 38 100 2" stroke="#a1f4ff" stroke-width="1.5" opacity=".73"/>
        <path d="M207 98c0-16 15-33 24-44-9 14-16 24-17 41-1 8-7 10-7 3Z" fill="white" opacity=".94"/>
        <path d="M263 41C288 73 302 96 285 120c10-25-1-44-22-79Z" fill="white" opacity=".45"/>
        <path d="M219 132q26 22 57 1-25 25-57-1" fill="white" opacity=".85"/>
        <g fill="white" opacity=".87"><circle cx="232" cy="118" r="3.4"/><circle cx="225" cy="125" r="1.6"/><circle cx="269" cy="111" r="2.1"/><circle cx="245" cy="95" r="1.8"/></g>
      </g>
      <use href="#shape" stroke="#41adff" stroke-width="1.2" opacity=".6"/>
      <g fill="url(#shine)">
        <circle cx="151" cy="82" r="8"/><circle cx="184" cy="52" r="3.6"/>
        <circle cx="348" cy="65" r="12"/><circle cx="321" cy="117" r="5"/>
        <circle cx="130" cy="136" r="3.8"/><circle cx="394" cy="93" r="4"/>
      </g>
    </svg>
  </div>
</template>

<style scoped>
.water { position: absolute; inset: 0 0 auto; height: 294px; pointer-events: none; overflow: hidden; background: radial-gradient(ellipse 35% 73% at 73% 43%, #67caff38, transparent), linear-gradient(to bottom, var(--mist), transparent 96%); }
.waves { position: absolute; inset: 0; width: 100%; height: 100%; mask-image: linear-gradient(to bottom, #000 57%, transparent 94%); }
.glass { position: absolute; height: 185px; left: calc(50% + min(24vw, 301px)); transform: translateX(-50%); top: 0; }
@media (max-width: 760px) {
  .glass { height: 132px; left: 82%; top: 5px; }
  .water { height: 210px; }
  .waves { width: 160%; left: -48%; }
}
@media (max-width: 540px) {
  .glass { height: 105px; left: 84%; top: 9px; }
  .water { height: 166px; }
}
</style>
