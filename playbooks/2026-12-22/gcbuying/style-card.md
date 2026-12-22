# Style card: Netrovert reference edits (2026-12-22)

Sources (uploaded by Netrovert, study craft only, never reuse footage/music/logos/voice):
- A `e840…16e1.mov` Raenest story film, 151.2s, 568x320 landscape, 30fps
- B `b6ea…ab.mov` Ridima, 60.0s, 720x1280 vertical, 30fps
- C `1fc7…41d4.mov` KriptoK, 75.4s, 540x960 vertical, 30fps
- D `4686…4560.mp4` Ridima, 60.1s, 1280x720 landscape, 30fps
Measured: recut analyze.py (copies in /tmp, scripts inspected: local ffmpeg/numpy/Pillow only) + 1fps contact sheets read by eye + ffmpeg scene/silence. No Whisper installed, so no machine transcript: spoken words below are read from burned-in captions on frames, labelled approximate. Breakdown.py sound/motion files under ref-A..D/breakdown/ (all completed): visual changes 36-45/10s at 5fps sampling, typed SFX 3.2-7.3/10s, SFX synced to a visual move 78-100% (A 100%, B 84%, C 78%, D 93%), whoosh median offset -27 to +9ms from move, whoosh is dominant type in all four (16-30 per video), then texture/hit/click.

## The common style in one line
A dramatised money-pain skit told with physical paper props on a cutting mat + a presenter to camera + real phone UI, where every spoken word appears on screen in scattered kinetic type, hero words explode in display type/colour, and the product arrives as the rescue at about one-third, then demo, benefits, logo end card.

## Measured numbers
| Ref | Dur | Shots (scene>0.3) | Avg/median shot | Cuts/10s | LUFS / true peak | Audio hits/10s |
|---|---|---|---|---|---|---|
| A Raenest | 151.2s | 35 | 4.32 / 2.53s | 2.2 (fastest 7) | -22.4 / -4.9 | 20.2 |
| B Ridima vert | 60.0s | 14 | 4.28 / 2.68s | 2.2 (fastest 4) | -11.4 / +0.7 | 19.8 |
| C KriptoK | 75.4s | 16 | 4.71 / 2.78s | 2.0 (fastest 5) | -12.5 / +1.6 | 22.2 |
| D Ridima land | 60.1s | 16 | 3.76 / 3.40s | 2.5 (fastest 4) | -17.3 / +0.3 | 22.5 |
Scene cuts undercount the real pace: inside long shots a new caption word, prop, UI screen, zoom or colour change lands every ~0.8-1.5s. Silence is rare: almost no gaps >0.5s except deliberate dramatic beats (A 72.2-73.1, 74.3-75.2; C 15.9-17.4 comedy pause; D 21.9-22.9 pre-reveal). B/C/D peaks clip above 0dBFS: do NOT copy that, master -14 LUFS, true peak -1dB.

## Structure (all four, same skeleton)
1. **Hook = pain in first 0-3s, no intro/logo.** A: extreme mouth close-up B/W "Rule number one… never show up empty handed". B: mini figure + handwritten "Detty December 2026 / I Promise You", "USDT ONLY CLUB!!". C: dark close-up "apparently, they lied to you, size doesn't matter, what matters is your performance". D: stressed at desk "…know headache… money", then mat + crypto tiles "CRYPTO".
2. **Problem dramatised as skit, 3s to ~30%.** Real locations/props, other characters by phone/chat bubbles, calendar/countdown, embarrassment. A: birthday in 12 days, broke, landlord/gig messages, failed interview, "3 DAYS TILL BIRTHDAY". B: restaurant "card or transfer ma? …one sec", desaturates to B/W "financially stranded…". C: director character interrupts "cut cut cut, what exactly are we talking about… never mind". D: magnifier over "Buyers", rates ₦1442/1447/1450, "TO TRUST? OR NOT TO TRUST?", "COMPLICATED" crossed out in red.
3. **Contrast line / reframe.** B: "rich in crypto / giftcards, broke in naira" torn ₦20. C: black/white cards "here's… your… prove it" (prove in red). A: "ONE DAY LEFT… bro why are you suffering? JUST USE RAENEST" (purple display type over night street).
4. **Product reveal ~30-40%, presenter + logo/wordmark in type.** B 17-18s "trade with [logo] Ridima". D 23s paper Ridima card on mat, 27s logo alone on mat. C 25s "KriptoK" lime over presenter. A 76-78s hand-drawn "Solana / Raenest" on red, then presenter in yellow on purple set.
5. **Demo = real phone UI, full-screen phone on brand ground.** B: purple crumpled-paper ground, phone centre, one UI screen per spoken beat (login, balance, trade list, network select, QR, receipt). D: purple wavy-grid ground, phone centre (deposit QR, processing, balance, gift cards), App Store/Google Play badges pop in on mat shot. C: phone held to camera, presenter desaturated behind, words wrap around phone ("perpetuals / trading / competition"). A: floating glass UI cards beside presenter (pounds, USDC 1:1, vault 5%, card, stocks, currencies), never covering his face.
6. **Benefits as a spoken list, each item = new visual.** Numbers get the biggest type: C "$2000 prize pool" vertical lime, "every 2 weeks", "top 3 traders split $14,000", paper "$200", "2 Filled Orders". D: "NOW / CRYPTO / CARDS / CURRENCY", "It's Super Convenient / FAST / easy to use" (each adjective bigger, different font). B: use-case props through phone screen (ball, toy car=fuel, "ASAKE TIX"=concert tickets, jewellery) then presenter holds the cutting mat itself as the joke.
7. **CTA/end card 2-6s, logo only, no new info.** B: circular pixel type "money made easy" rotating around logo on black, then purple crumpled ground + Ridima, ~54-59s. D: "will you be trying [phone] TODAY?" arc type on mat, cut to black, Ridima logo fades up 58-60s. C: spotlight circle blue→green, hand counts winners, close-up glasses "are you in?" (question CTA, no logo card). A: QR + signup code card on purple ~145-151s held ~6s.

## Captions and typography (the signature)
- **Word-by-word kinetic captions, NOT bottom subtitles.** 1-3 words on screen at a time, each word lands on its spoken beat, builds a scattered sentence across the frame, then clears. Placement follows negative space and eye-line: beside head, above shoulders, bottom corners, wrapping around phone/props, sometimes split left/right of subject ("bank transfer … then?", "bro why you suffering?", "here's … how … it WORKS").
- **Small words:** lowercase, clean grotesque sans (Inter/Helvetica-like), medium-bold, white (yellow in C's dark scenes, purple/lime on light), ~2.5-4% of frame height, no box, no stroke or very subtle shadow. Sentence case only for brand names.
- **Hero word:** one per sentence/beat, 8-20% of frame height, heavy condensed/display or extra-bold grotesque, ALL CAPS or Title Case, accent colour (red pain, lime/yellow benefit, purple brand, cyan). Examples: "empty handed" red, "HOW DO I GET PAID?" red condensed filling width, "ONE DAY LEFT", "JUST USE RAENEST" purple, "USDT ONLY CLUB!!" pixel/block, "REALLY fast" lime, "prove it", "NOT account size", "AND" huge white with tiny "that's / not / all" around it, "Started" fat rounded white, "FAST" slab.
- **Third type voice = handwriting.** Marker/script for human annotations: calendar notes, "your boy is broke" scratched on red, "converting" diagonal script, "here's how to get" script over "Started", paper signs, stick figures $10k/$400, "$200 / 2 Filled Orders" blue marker. Digital type = product/claims, handwriting = person/problem. Keep that split.
- **Mixed-font stacking:** small script word + huge display word + small sans word in one lockup is constant. Numbers always biggest. Punctuation is expressive: "jewelry???", "stranded…" red, "TODAY?".
- Text animates in fast (pop/slide/scale over ~3-6 frames), holds while spoken, hard-cuts out with next word. No bouncing, no glow, no karaoke highlight bar.

## Colour, sets, camera, props
- **Grounds rotate by act:** real location (warm practical light) → green cutting mat top-down (B/C/D; blue mat in A) → brand colour field (purple crumpled paper B, purple wavy grid D, purple studio A, magenta/pink room C) → black/white type card → back to mat for CTA. Colour change = chapter change.
- Palette measured: purple dominates (#2C1954 B 40%, #4F20A9 A 23%, #BA9DFA/#9C89D1 D), mat green/teal (#1D8674 D 29%), red for pain/deadline, lime/yellow-green for money/win, magenta-pink practicals on presenter. Skin stays natural, saturation high but not neon-clipped.
- **Camera:** locked-off tripod presenter medium shot (waist-up vertical, desk medium landscape), top-down locked mat shots, occasional slow push-in/punch-in scale on presenter for emphasis, handheld only in skit locations. Subject centred or rule-of-thirds with deliberate empty side for type/UI.
- **Props are physical first:** paper signs/cards, calendar, sticky note, magnifier, torn banknote, gift cards, cash, phone. Hands enter frame to place/point/cross out (stop-motion feel: prop appears between cuts, hand points at exact word). Digital graphics only for UI, logo, type, chat bubbles.
- **Chat/notification bubbles** float in as rounded white/black pills with avatar + tiny text (landlord, Reggie, PayPal "not available in your country", bank). They carry plot, timed like dialogue.
- Split-screen for two places/people (A London UK / Lagos Nigeria phone calls, labels bottom corners in red/white lowercase).

## Motion and transitions
- Hard cuts on word/beat are 90% of transitions. Others: whip/blur pan (C 9.5s director interrupt), colour flash/desaturate for stranded moment (B 9-10s, A B/W inserts), scale punch-in on hero word, phone/UI card slide+fade, prop pop-in, spotlight circle wipe (C end), arc/circular type rotation (B/D end).
- No dissolves except logo fade at very end. No generic CapCut templates, no sparkles/glows.
- Within-shot motion: presenter gestures on stressed words, head turns to type/UI, points at floating card; editor adds slight scale drift so locked shots never feel dead >3s.

## Sound (measured + structure; confirm by ear on build)
- Voice is continuous, fast, conversational Nigerian English, direct to camera or VO over skit; music bed under everything, ducked under voice, SFX dense (~20 audio events/10s incl. speech). D breakdown: 5.0 typed SFX/10s, 93% synced to a visual move, whoosh dominant (21), hits on hero type (peak -3.5 to -5dB, offset ~0ms), clicks on cuts/props, swell on reveal. Rule: every prop pop, type hero, UI change and cut-to-new-ground gets a whoosh/pop/click/hit landing within ~1 frame of the visual; hero reveal gets the one big hit; paper sounds on mat props, phone ding on notifications, cash sounds on money. No SFX repeats back-to-back. Dramatic silence only before reveal/CTA question.

## Exact rules for Netrovert's edit
1. Follow his footage orientation; 30fps; hook pain/conflict visible + first caption word by 0.5s, no logo/intro.
2. Shot changes median ~2.5-3.5s; if a shot runs longer, new word/prop/UI/zoom every 0.8-1.5s. Nothing static >3s.
3. Captions word-by-word on the spoken word (±2 frames), 1-3 words/page, lowercase grotesque 2.5-4% height, placed in negative space around subject, never a fixed bottom subtitle bar, never over face/phone UI.
4. One hero word per sentence: display/condensed, 8-20% height, caps, accent colour; numbers biggest of all.
5. Handwriting/marker type only for human/problem annotations and paper props; digital type for product/claims.
6. Acts by ground: location/skit → cutting-mat top-down props → brand colour field + phone UI → type card → mat/logo CTA. Colour change marks chapter.
7. Physical props before graphics: paper sign, calendar, cash/card, phone in hand; hands place/point/cross out on the word.
8. Real UI only, phone centred on brand ground or floating card beside presenter; one screen per spoken beat; badges/logo once at demo/CTA.
9. Hard cuts on words/beats; whip, desaturate, punch-in, spotlight only as named signature moves, max one per act.
10. SFX on every reveal (whoosh/pop/click, hit only on hero/reveal, paper/phone/cash foley), music ducked, voice on top, master -14 LUFS / -1dBTP, no clipping, silence only as a deliberate beat.
11. Structure: pain hook 0-3s → dramatised problem to ~30% → contrast/reframe → product reveal 30-40% → UI demo → benefit/number list → question or logo CTA held 2-6s.
12. Copy craft only: no reference footage, music, logos, brand names, or exact lines in his video.

## Unclear / needed from Netrovert when his video+script arrives
- His footage orientation/length, script/VO timing, brand colours/logo/UI screens, whether presenter-to-camera, skit, or VO-only.
- Exact fonts are not identifiable from frames (grotesque + condensed display + marker script is the spec; pick licensed equivalents and show stills).
- Music/SFX licensing: references' tracks cannot be reused; need licensed/own bed + SFX or approval to source.
- No machine transcript was possible (no Whisper); caption wording here is frame-read, so do not quote reference lines as exact speech.
