<script setup lang="ts">
// 固定星光和水纹的位置，输入时保持画面静止。
const wave = (n: number) => (Math.sin(n * 71.481) + Math.cos(n * 147.42) + 2) / 4
const stars = Array.from({ length: 135 }, (_, i) => ({
  x: (i * 317.9) % 800, y: (i * 69.21) % 448, r: 0.45 + wave(i) ** 3 * 1.65,
}))
const ripples = Array.from({ length: 275 }, (_, i) => ({
  x: (i * 233.63) % 800, y: 579 + i * 1.56, w: (3 + 60 * wave(i)) * (0.45 + i / 180),
}))
const glimmers = Array.from({ length: 145 }, (_, i) => ({
  x: 465 + (wave(i) - .5) * (112 + i * 2.7),
  y: 576 + i * 2.3, w: (7 + wave(i + 8) * 42) * (0.7 + i / 90),
}))
</script>

<template>
  <svg class="scene" aria-hidden="true" viewBox="0 0 800 1000" preserveAspectRatio="xMidYMid slice">
    <defs>
      <linearGradient id="dusk" x2="0" y2="1">
        <stop stop-color="#071a43"/><stop offset=".36" stop-color="#194e9e"/>
        <stop offset=".67" stop-color="#417ece"/><stop offset=".9" stop-color="#9cbde5"/>
        <stop offset="1" stop-color="#ffcfad"/>
      </linearGradient>
      <radialGradient id="halo">
        <stop stop-color="#ffebbe" stop-opacity=".58"/><stop offset=".45" stop-color="#ffe5c2" stop-opacity=".17"/>
        <stop offset="1" stop-color="#ffdbb2" stop-opacity="0"/>
      </radialGradient>
      <linearGradient id="moon" x2="0" y2="1">
        <stop stop-color="#fffcee"/><stop offset="1" stop-color="#ffe4b3"/>
      </linearGradient>
      <linearGradient id="river" x2="0" y2="1">
        <stop stop-color="#8cc6ed"/><stop offset=".22" stop-color="#4281cb"/>
        <stop offset=".6" stop-color="#164a9c"/><stop offset="1" stop-color="#071d48"/>
      </linearGradient>
      <linearGradient id="sail" x1="0" y1="1" x2=".9" y2=".2">
        <stop stop-color="#6ca5d7"/><stop offset=".75" stop-color="#d0e5f1"/><stop offset="1" stop-color="#fff6da"/>
      </linearGradient>
      <linearGradient id="silk" x2="0" y2="1">
        <stop stop-color="#fff4d1"/><stop offset="1" stop-color="#f5af8e"/>
      </linearGradient>
      <linearGradient id="wake" x2="0" y2="1">
        <stop stop-color="#0a326a" stop-opacity=".86"/><stop offset="1" stop-color="#0a326a" stop-opacity="0"/>
      </linearGradient>
      <g id="frond">
        <path d="M0 0Q26 -36 77 -4Q42 -16 0 0"/>
        <path d="M1 0Q32 -30 77 -4M18 -7l-1 10m9 -13-3 13m11 -14-1 10m9 -11 1 13m5 -12 6 13m4 -10 4 10m4 -7 5 9"
          fill="none" stroke="currentColor" stroke-width="2"/>
      </g>
      <g id="date-palm" fill="currentColor">
        <path d="M-5 1Q-2 -77 10 -146L15 -146Q6 -75 7 1Z"/>
        <g transform="translate(12 -144)">
          <use href="#frond" transform="rotate(15)"/><use href="#frond" transform="rotate(46) scale(.85)"/>
          <use href="#frond" transform="rotate(-26) scale(1.1)"/><use href="#frond" transform="rotate(-57) scale(.76)"/>
          <use href="#frond" transform="scale(-1 1) rotate(26)"/><use href="#frond" transform="scale(-1 1) rotate(56) scale(.73)"/>
          <use href="#frond" transform="scale(-1 1) rotate(-8) scale(1.25)"/><use href="#frond" transform="scale(-1 1) rotate(-40) scale(.9)"/>
        </g>
      </g>
      <g id="felucca">
        <path d="M-80 -10Q-26 3 57 -8L76 -14 59 0Q7 7 -51 3Z" fill="#061e49"/>
        <path d="M-52 -10L-44 -18H-7L5 -8M7 -8L16 -15H39L47 -6" fill="#112e57"/>
        <path d="M-80 -11Q-18 1 59 -9L76 -15" fill="none" stroke="#fbd6a0" stroke-width="2"/>
        <path d="M-8 -6L-10 -132M-65 -224L48 -12M-61 -216L-64 -16M-56 -202L70 -15" stroke="#112c57" stroke-width="2" fill="none"/>
        <path d="M-62 -216Q-79 -111 -77 -63L33 -33Z" fill="url(#sail)"/>
        <path d="M-62 -216Q-68 -138 -77 -63L-44 -53Q-55 -90 -62 -216" fill="#6298d0" opacity=".65"/>
        <path d="M-62 -216L33 -33 -5 -43Q-17 -101 -62 -216" fill="url(#silk)" opacity=".73"/>
        <path d="M-63 -224L-90 -224 -82 -219 -103 -215 -60 -218" fill="#ffad72"/>
        <path d="M-63 -220L38 -24" stroke="#ffedc3" stroke-width="2"/>
        <path d="M-70 9H54L23 13 55 16 -11 19 31 21 -30 27 14 31 -21 38 -12 65 -65 67 -46 35 -69 32 -36 26 -63 22 -23 16Z" fill="url(#wake)"/>
      </g>
      <path id="bird" d="M-15 -3Q-7 -5 0 3Q6 -6 17 -5Q6 -3 0 7Q-7 -1 -15 -3" fill="#102d61"/>
    </defs>
    <path fill="url(#dusk)" d="M0 0H800V590H0z"/>
    <g fill="#e5f6ff">
      <circle v-for="(s,i) in stars" :key="i" :cx="s.x" :cy="s.y" :r="s.r" :opacity=".25 + wave(i + 9) * .62"/>
      <path v-for="([x,y],i) in [[200,247],[593,138],[667,316],[324,173],[110,374]]" :key="'light'+i"
        :transform="'translate('+x+' '+y+')'" d="M0 -7L1 -1 6 0 1 1 0 7 -1 1 -6 0 -1 -1Z"/>
    </g>
    <circle cx="466" cy="384" r="247" fill="url(#halo)"/>
    <circle cx="466" cy="384" r="80" fill="url(#moon)"/>
    <g fill="#fff6e0" opacity=".34">
      <path d="M306 422Q366 412 420 419L557 418 464 423Z"/>
      <path d="M492 394L700 391 778 396Z"/>
      <path d="M27 453L241 451 335 457Z"/>
      <path d="M581 447L660 439 744 443Z"/>
    </g>
    <use href="#bird" transform="translate(283 377) rotate(16) scale(.92)"/>
    <use href="#bird" transform="translate(327 349) rotate(-12) scale(.64)"/>
    <use href="#bird" transform="translate(355 381) scale(.45)"/>
    <path d="M0 487Q62 464 164 500T377 520Q434 493 547 505T800 443V585H0" fill="#637eb8"/>
    <path d="M0 506Q105 531 224 516T475 544Q560 516 654 512L800 480V584H0" fill="#435e9b"/>
    <path d="M0 572L110 480 218 569 294 515 368 574Z" fill="#314f8d"/>
    <path d="M110 480L218 569 153 568Z M294 515L368 574 316 573Z" fill="#233e78"/>
    <path d="M0 551Q145 528 280 555T512 562L697 534 800 558V590H0" fill="#28467d"/>
    <path d="M0 574H800V1000H0Z" fill="url(#river)"/>
    <g stroke-linecap="round">
      <path v-for="(r,i) of ripples" :key="i" :d="'M'+r.x+' '+r.y+'h'+r.w" :stroke="i%2 ? '#aedcff' : '#053577'"
        :stroke-width=".6 + i/170" :opacity=".09 + .29*wave(i+25)"/>
      <path v-for="(r,i) of glimmers" :key="'gold'+i" :d="'M'+(r.x-r.w/2)+' '+r.y+'h'+r.w"
        stroke="#fff0b9" :stroke-width=".75+wave(i+18)*2.95" :opacity="(.95-i/163)*(.28+.73*wave(i+2))"/>
    </g>
    <g fill="#163870" color="#163870">
      <path d="M0 554L23 549 78 562 172 556 188 563 251 568 296 581 353 588H0ZM800 523Q745 551 669 547L614 567 547 576 527 583H800"/>
      <use href="#date-palm" transform="translate(640 561) scale(.27)"/>
      <use href="#date-palm" transform="translate(680 556) scale(.4)"/>
      <use href="#date-palm" transform="translate(719 558) scale(-.29 .29)"/>
      <use href="#date-palm" transform="translate(192 564) scale(.25)"/>
      <use href="#date-palm" transform="translate(240 570) scale(-.18 .18)"/>
      <path d="M593 572v-16h10v8h7v-19h3v-7l2 -5 3 5v7h2v13h5v-8q8 -13 16 0v16l13 3v8Z"/>
    </g>
    <g fill="#ffd69c">
      <circle v-for="n in 32" :key="n" :cx="n<20 ? 554+n*12 : 3+(n-20)*19" :cy="n<20 ? 574-n*.45-8*wave(n) : 569-6*wave(n)" :r=".8+wave(n)*1.5"/>
    </g>
    <use href="#felucca" transform="translate(552 638) scale(-.36 .36)" opacity=".82"/>
    <use href="#felucca" transform="translate(328 740) scale(1.05)"/>
    <path d="M50 749Q197 729 289 744M104 755Q190 738 312 748M411 736l68 2" stroke="#cce9ff" stroke-width="1.3" opacity=".65" fill="none"/>
    <g color="#0e3264" fill="currentColor">
      <path d="M800 618L739 639 707 653 642 663 607 671 800 674Z"/>
      <use href="#date-palm" transform="translate(731 656) scale(.91)"/>
      <use href="#date-palm" transform="translate(774 641) scale(-.64 .64)"/>
    </g>
    <g fill="#071d42" color="#071d42">
      <path d="M0 764L95 778 126 796 168 803 230 832 276 843 169 847 0 852Z"/>
      <use href="#date-palm" transform="translate(100 795) scale(-1.47 1.47) rotate(12)"/>
      <use href="#date-palm" transform="translate(30 781) scale(1.85) rotate(-6)"/>
      <use href="#date-palm" transform="translate(125 809) scale(.69) rotate(8)"/>
      <path d="M0 1000V932Q187 980 440 954T800 867V1000Z"/>
      <path v-for="i in 130" :key="i" :transform="'translate('+(565+wave(i)*280)+' '+(939+wave(i+13)*59)+') rotate('+(wave(i+90)*100-50)+') scale('+(wave(i+3)*2+.2)+')'"
        d="M0 0Q-18 -28 -17 -77Q-12 -32 4 -5V23Z"/>
    </g>
  </svg>
</template>

<style scoped>
.scene { position: absolute; inset: 0; width: 100%; height: 100%; }
@media (max-width: 820px) and (orientation: portrait) {
  .scene { height: 130%; top: -12%; }
}
</style>
