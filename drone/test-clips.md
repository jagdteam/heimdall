# The 10 test clips

The people count's check (decision 0007 step 3) is the right count in at least 9 of these 10 clips. They are filmed on a phone before the drone flies, from about where the drone would be, so the count can be tried on the hard cases first. `README.md` (Count people) covers running the check.

## Before filming

- Ask everyone who will be on camera, and film only those who agree. Tell them the clip is a test for a class project, is kept in a Google Drive folder shared with the team only, never goes in git or anywhere public, and is deleted by hand if they ask (decision 0009 in the team brain).
- Make one folder on the team Drive for the clips, shared with the team only, not "anyone with the link".

## How to film every clip

- Landscape (phone on its side), except clip 10. The Tello's camera is landscape, 4:3.
- About 1.5 to 2 m up, tilted a little down, as a drone hovering in a room would see. Hold the phone at arm's length above your head, or stand on a chair.
- 10 to 15 s, held as still as you can.
- The same people in view the whole clip: nobody walks in or out. The clip's count is the number of people in view for most of it, so a clip where people come and go has no single right answer.
- No photos, posters, screens, or mirrors with people in them. The model counts a person in a picture as a person.
- The phone's normal video setting. `.mp4` or `.mov` are both fine.

## The shots

| # | File name | Who is in view | People |
|---|---|---|---|
| 1 | `01-empty.mp4` | Nobody. An empty room, chairs and a table in view. | 0 |
| 2 | `02-one-standing.mp4` | One person standing, facing the camera, 2 to 3 m away. | 1 |
| 3 | `03-one-walking.mp4` | One person walking slowly back and forth across the room, staying in view. | 1 |
| 4 | `04-two-apart.mp4` | Two people standing a few metres apart. | 2 |
| 5 | `05-three-overlapping.mp4` | Three people close together, one partly behind another. | 3 |
| 6 | `06-four-seated.mp4` | Four people sitting at a table or on a couch. | 4 |
| 7 | `07-two-far.mp4` | Two people at the far end of a long room or hallway, 6 m or more away. | 2 |
| 8 | `08-two-half-hidden.mp4` | Two people, one half hidden behind a door frame or a piece of furniture. | 2 |
| 9 | `09-three-dim.mp4` | Three people with most of the lights off, but not dark. | 3 |
| 10 | `10-two-portrait.mp4` | Two people standing, filmed with the phone upright (portrait). | 2 |

Rename each file to its name above (keep `.mov` if that is what the phone made). If a shot cannot be filmed as written, film the closest you can and put the real number of people in `clips.csv`; the number must match what is in view, not what the table says.

## The manifest

Put `clips.csv` in the same Drive folder. It has a header line, then one line per clip with its file name and its number of people:

```
clip,people
01-empty.mp4,0
02-one-standing.mp4,1
03-one-walking.mp4,1
04-two-apart.mp4,2
05-three-overlapping.mp4,3
06-four-seated.mp4,4
07-two-far.mp4,2
08-two-half-hidden.mp4,2
09-three-dim.mp4,3
10-two-portrait.mp4,2
```

A spreadsheet saved as CSV works too. To run the check, download the folder and follow `README.md` (Count people). A clip that is counted wrong stays in the set: the check is how well the count does on clips it has not been tuned for.
