# Video Requirement: UNION vs UNION ALL

## Goal
Create an engaging, technically accurate 60-second vertical educational video comparing SQL `UNION` and `UNION ALL` for junior developers. Use the existing AI Video Factory services and agent skills; do not implement new services.

## Audience and format
- Audience: Junior SQL developers
- Duration: approximately 60 seconds
- Resolution: 720 x 1280 (9:16), 24 fps
- Narration: Thai
- Subtitles: English
- Tone: friendly, concise, practical
- Existing IT Mascot: reuse the established character design from the project's Character-Prompts knowledge, if accessible. Do not redesign the mascot.

## Learning objectives
Explain accurately:
1. `UNION ALL` combines the rows returned by two compatible SELECT queries and retains duplicates.
2. `UNION` combines the results and eliminates duplicate result rows (considering all selected columns).
3. Duplicate elimination may add work, so `UNION ALL` can be more efficient when deduplication is not required; actual performance depends on the query, data, optimizer, and database engine.
4. Neither operator guarantees output order without a final `ORDER BY`.

## Demonstration data
Use two small result sets with the same single column, `customer_id`:
- Query A returns: 1, 2, 2
- Query B returns: 2, 3
- `UNION ALL` result: 1, 2, 2, 2, 3 (five rows, illustrative ordering only)
- `UNION` result: 1, 2, 3 (three distinct rows, illustrative ordering only)
Show duplicates clearly using color or grouping, not generated text embedded in background images. The SQL examples should use valid syntax and compatible columns.

## Narrative and scene requirements
- **Hook (0–5s):** Ask a curiosity-provoking question: "UNION กับ UNION ALL ต่างกันแค่คำเดียว แต่ทำไมผลลัพธ์และ Performance ถึงต่างกัน?"
- **Concept (5–15s):** Introduce two result sets with a duplicate value.
- **UNION ALL (15–28s):** Animate all rows being appended, including duplicates. Show five resulting rows.
- **UNION (28–42s):** Animate duplicate removal and show three resulting rows. Avoid claiming a specific internal algorithm is always used.
- **Performance (42–53s):** Explain that removing duplicates may incur extra processing, and recommend `UNION ALL` when duplicates are acceptable. Do not promise fixed speedups.
- **Ending (53–60s):** Recap: "ต้องการเก็บข้อมูลซ้ำ ใช้ UNION ALL; ต้องการผลลัพธ์ไม่ซ้ำ ใช้ UNION". Finish naturally with a brief reminder to check the execution plan for real performance.

## Visual direction
- Modern, polished 2D technology illustration with consistent navy, cyan, and purple palette.
- Keep backgrounds attractive but uncluttered, with visual depth and subtle motion where supported.
- **Background generation prompts must explicitly specify:** no text, no letters, no numbers, no SQL code, no UI labels, no watermarks.
- Render SQL snippets, data values, labels, and English subtitles as crisp video overlays, not as part of generated background images.
- Use the mascot sparingly so it does not obscure the data comparison; leave space for subtitles.
- Use smooth transitions and visually clear Before/After comparison.

## Agent workflow and review gates
1. Read `AGENTS.md`, relevant `SKILL.md` files, and character/visual guidelines before invoking services.
2. Draft a timestamped storyboard with Thai narration, English subtitle text, and visual instructions per scene.
3. **Stop for human review of the storyboard and prompts.**
4. After approval, generate images using existing services; inspect generated assets for unwanted text/artifacts.
5. **Stop for human review of images.**
6. Produce video YAML strictly following the existing generate-video service schema and examples. Do not invent unsupported effect parameters.
7. Validate the YAML and **stop for approval** before invoking generate-video.
8. Generate the MP4 and report output locations, assumptions, and any quality issues.

## Deliverables
- `storyboard.md`
- Scene-specific image prompts and generated images
- Validated video YAML
- Final MP4
- Brief review checklist: SQL accuracy, hook, ending, backgrounds, subtitle readability, mascot consistency, audio timing

## Acceptance criteria
- Both operators and their duplicate behavior are explained correctly.
- The sample results are correct; no implied guaranteed row order.
- Performance claims are qualified, not absolute.
- Thai narration and English subtitles match the scenes.
- No malformed text is embedded in AI-generated backgrounds.
- Existing services are reused and approval gates are respected.