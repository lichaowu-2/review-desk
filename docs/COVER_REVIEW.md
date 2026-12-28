# Reviewing covers

[中文版](COVER_REVIEW.zh-CN.md)

This page describes a way of working, not a feature. It covers thumbnails, posters and book or album covers: anything that people first meet small, among others. Where review-desk already does a step, the command is given. The rest is up to you or your assistant.

## 1. Look at the size people will see

A cover that works on a full screen can fail in a list. Prepare each candidate in two forms:

- the full image, for details, edges and text
- a small copy at the size it has in the real list, for example on a phone

Look at the small one first. Can you read the words? Do you recognize the subject? What do you see first? Only then open the full image.

Check your platform for the real display size and for other crops. If the same cover is also shown in another shape, export that crop and review it as well. A screenshot of a real list with your cover in it is better still, because it shows the neighbors it competes with.

## 2. Put candidates side by side

Make one image per candidate and one contact sheet with all of them, at the same scale and with a visible letter on each. Number the files so that the order is fixed:

```
covers round 1/
  0 contact sheet.png
  1 candidate A.png
  2 candidate B.png
  3 candidate C.png
```

```sh
python -B review_desk.py add "covers round 1" --title "Cover, round 1" --ask "Which one, and what bothers you about it?"
```

The page gives every image of a folder its own letter in file order, so the contact sheet would be A here. Refer to candidates by the letter drawn on them or by file name, not by the letter of the page.

- Make candidates differ in idea, not in small details. Three real alternatives say more than ten variants.
- One round per item. Refine only the chosen one, and register it as a new version.
- Ask for a reason with the choice. "B, because the face is readable" helps the next round. "B" alone does not.
- "None of them" is a valid answer. Ask what is missing.

If the choice comes with other questions, put them into a survey (see the README) and mention the candidates by name.

## 3. Pin comments to the picture

"The title is too close to the edge" is clear only if everyone looks at the same title. Use Point for one spot and Box for an area, then write what is wrong there. Comments on the whole picture go into the overall comment.

Marks are stored as fractions of the width and height, from 0 to 1 starting at the top left, together with the pixel size of the image. So the same mark can be found again on an export of another size, as long as the crop is the same:

```
pixel x = x * width of the export
pixel y = y * height of the export
```

An assistant should repeat each comment with its number and what it found at that place before changing anything. A mark that points at the wrong element shows up at once that way.

## 4. Compare old and new

Save the correction as a new file and register it with `--prev`. The page then shows the comments on the earlier version below the new one.

```sh
python -B review_desk.py add "cover v2.png" --title "Cover v2" --prev R-1
```

The desk does not overlay two versions. For small changes, make a comparison image: old on the left, new on the right, same scale, with an enlarged detail for every comment. Go through the comments one by one. Then look at the small copies again, because a fix for the full image can hurt the small one.

## 5. Write the result down as data

Every round is a small record of taste. If you keep it in the same shape each time, you can learn from it later. Keep, for each round:

- which candidates were shown, including the rejected ones, and where the files are
- which was chosen, or that none was
- the reason in the reviewer's own words, unedited
- comments with their positions
- the version that was finally used

`show R-1` returns comments, positions, decision and versions as JSON. The candidates and the choice are yours to add, for example:

```json
{
  "round": "2030-01-15 / 1",
  "review": "R-1",
  "shown": ["candidate A.png", "candidate B.png", "candidate C.png"],
  "chosen": "candidate B.png",
  "reason": "The word is readable even when it is tiny.",
  "final": "cover v2.png"
}
```

If the reviewer can move things around in an editor, also save the arrangement before and after: which element, old and new position, size and angle. A correction made by hand says more than a sentence about it.

## 6. Learn from it, carefully

- Collect first. A few rounds are anecdotes, not rules.
- Rejected candidates matter as much as chosen ones. Without them you only know what existed, not what was preferred.
- Keep facts and guesses apart. "Chose B over A and C" is a fact. "Likes warm colors" is a guess. Note which rounds it comes from, and drop it when later rounds disagree.
- Show a guess to the reviewer before using it. They can confirm it, correct it or say it was a one-off.
- Preference is not performance. What the reviewer likes and what an audience clicks are two records. Titles, topics and timing change the numbers too.
- Use the result to prepare better candidates, never to skip the review. The choice stays with the person.

These records describe someone's taste. Treat them as personal data and keep them out of public repositories.
