<script lang="ts" module>
  // 24×24 stroke icons
  const P = {
    speak: 'M4 9.5h3.5L12 5.5v13l-4.5-4H4zM15.5 9a4 4 0 010 6M18 6.5a7.5 7.5 0 010 11',
    voices: 'M9 11a3.5 3.5 0 100-7 3.5 3.5 0 000 7zM2.5 20c.8-3.4 3.4-5.5 6.5-5.5s5.7 2.1 6.5 5.5M17 8v6M20 6.5v9',
    transcribe: 'M5 6h14M5 10h14M5 14h9M5 18h6',
    mic: 'M12 15a3.5 3.5 0 003.5-3.5v-5a3.5 3.5 0 00-7 0v5A3.5 3.5 0 0012 15zM5.5 11.5a6.5 6.5 0 0013 0M12 18v3',
    upload: 'M12 15V4M7.5 8.5L12 4l4.5 4.5M5 15v3.5A1.5 1.5 0 006.5 20h11a1.5 1.5 0 001.5-1.5V15',
    download: 'M12 4v11M7.5 10.5L12 15l4.5-4.5M5 15v3.5A1.5 1.5 0 006.5 20h11a1.5 1.5 0 001.5-1.5V15',
    play: 'M7.5 5v14l11-7z',
    stop: 'M7 7h10v10H7z',
    pause: 'M7 5h3.5v14H7zM13.5 5H17v14h-3.5z',
    trash: 'M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3',
    x: 'M6 6l12 12M18 6L6 18',
    check: 'M5 12.5l4.5 4.5L19 7.5',
    chevron: 'M6 9l6 6 6-6',
    copy: 'M9 9h10v10H9zM5 15V5h10',
    sun: 'M12 16a4 4 0 100-8 4 4 0 000 8zM12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4',
    moon: 'M20.5 14.5A8.5 8.5 0 119.5 3.5a7 7 0 0011 11z',
    plus: 'M12 5v14M5 12h14',
    search: 'M11 18a7 7 0 100-14 7 7 0 000 14zM21 21l-4.3-4.3',
    braces: 'M8 4C6 4 5 5 5 7v2c0 1.2-.7 2.3-2 3 1.3.7 2 1.8 2 3v2c0 2 1 3 3 3M16 4c2 0 3 1 3 3v2c0 1.2.7 2.3 2 3-1.3.7-2 1.8-2 3v2c0 2-1 3-3 3',
    pencil: 'M4 20h4L19 9l-4-4L4 16zM13.5 6.5l4 4',
    sliders: 'M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0M14 4v4M8 10v4M16 16v4',
    reuse: 'M4 12a8 8 0 0113.7-5.6L20 8.5M20 4v4.5h-4.5M20 12a8 8 0 01-13.7 5.6L4 15.5M4 20v-4.5h4.5',
    wave: 'M3 12h2M7 8v8M11 5v14M15 9v6M19 11v2',
  } as const;
  export type IconName = keyof typeof P;
</script>

<script lang="ts">
  let { name, size = 18 }: { name: IconName; size?: number } = $props();
</script>

<svg width={size} height={size} viewBox="0 0 24 24" fill={name === 'play' || name === 'stop' || name === 'pause' ? 'currentColor' : 'none'} stroke="currentColor"
     stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d={P[name]} /></svg>
