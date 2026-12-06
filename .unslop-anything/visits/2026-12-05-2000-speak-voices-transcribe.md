# Dr. Unslopovich's treatment: Speak, Voices, Transcribe

Verdict before: Sound product in a template's clothes: default violet, a bordered card around everything, and the browser's grey audio pill repeated down the page.
Stack: Svelte 5 + Vite web app (desktop and phone)
Reviewed: Speak, Voices, Transcribe, header, sign-in; running app at 1280 (light, dark) and 390 (light)
Direction (agreed): amber "on air" accent, warm paper/ink neutrals, real waveforms as the signature, the spoken text set in a serif like a script.

Score before: 16/24 Outpatient. Task path 3 · Truth 4 · Native fit 3 · States 3 · Access 2 · Specificity 1
Score after:  20/24 Outpatient. Task path 3 · Truth 4 · Native fit 4 · States 3 · Access ~3 · Specificity 3
- Task path 3 -> 3
- Truth 4 -> 4
- Native fit 3 -> 4
- States 3 -> 3
- Access 2 -> ~3
- Specificity 1 -> 3

Fixed
- Transcribe: the panel's class clashed with the text-field class, so dropdowns and the prompt box had no visible edges.
- Header: the connection state was a colored dot only. It now has words when not connected, a different shape per state, and a screen-reader label.
- Stock <audio controls> everywhere replaced by Wave.svelte:
  - a waveform drawn from the real audio, decoded at 3 kHz and loaded only when on screen;
  - click, drag and arrow-key seeking, with the position announced;
  - one take plays at a time.
- Cards replaced by divided lists for takes, voices and transcripts. The composer, the new-voice form and the transcript result are the only raised sheets.
- Single-model dropdowns and the blocked Style field are no longer disabled boxes: the model shows as text, and Style gives way to a line linking to Describe.
- Smaller fixes:
  - the voice name field got a label;
  - the phone's bottom bar is opaque;
  - sliders were restyled with a focus ring;
  - the "Show the API call" wording now matches on both pages;
  - the upload hint lists the formats actually tested.

Open (Ask first)
- Takes.svelte remove(): deleting a take is immediate, with no confirmation and no undo. This was true before the treatment. Proposed fix: hide the row and show an undo toast, then delete after 5 s.
- On a phone, the full settings panel sits between the composer and the takes. Folding the rarely changed settings would move controls, so it needs a decision.

Not checked
- Performance: not profiled. Waveforms decode each visible take once; a large page of takes fetches each one's audio.
- 200% zoom, a screen reader, Safari and Firefox (the range and decode paths were checked in Chrome only), and the sign-in and password screens on screen (read from code only).

Self-check
1. Cover the logo: the waveforms and the script serif mark it as a speech tool; the settings column alone is still a generic form.
2. Neighbor test: a generic text-to-speech page would ship stock players and cards. Waveforms from the real audio are the decision changed.
3. Containers: down from 5+ cards per page to 1 sheet.
4. Colors: amber only on Speak, Transcribe, playing and recording, and the selected saved voice. Status colors carry state with text backup.
5. Dots: the connection dot has words and a shape per state; the recording dot sits beside its running time.
6. Task: the Speak button and ⌘↵ are unchanged.
7. Detector: clean. Four reviewed exceptions are marked inline with reasons.
8. Fresh look: it flagged disabled fields, mismatched labels and scattered actions; all three were fixed. It also flagged the take shown twice (kept by design) and the timing details (kept, useful).
9. Not checked: see above.
