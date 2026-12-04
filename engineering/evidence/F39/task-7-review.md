# F39-T7: the five answer clips for erdos-753, reviewed

Each clip was drafted at preview quality, then read against two questions: does it answer what
was asked, and does it show something the main video does not. The review read every row's
narration beside the frame the row ends on (one contact sheet per clip), the captions' timings
from the manifest, and the mathematics against the statement named and the explanation's own
line. A clip that failed either question was redrawn before the final render.

All five are `asked_by: drafter`: nobody asked them, and the page says so.

| Clip | Pinned at | The line it answers | Seconds |
|---|---|---|---|
| why-no-choice | p1r2 | "these three lists of two colours on each side admit no proper choice" | 35 |
| halls-condition | p3r3 | "Hall's condition holds at once" | 34 |
| why-random | p4r3 | "So deal every colour to one class" | 43 |
| counting-maps | p4r5 | "Lean counts maps instead of using probability" | 38 |
| why-halve | p5r1 | "Case one pays a logarithm in the total vertex count" | 46 |

## why-no-choice — "Why do these lists admit no proper choice?"

- **Answers it?** Yes. Three steps, each one a row: a colour used on one side is barred from the
  other; each colour is missing from one of a side's three lists, so a side needs two colours;
  two sides sharing none need four, and the lists hold three.
- **Shows something new?** Yes. The main video states the fact and moves on. The clip tries
  each colour on one side and shows which list refuses it, then counts slots: two on the left,
  one on the right, one empty.
- **Checked:** the lists are the main video's, {1,2}, {1,3}, {2,3} on each side; the closing
  frame's failed choice (1,1,2 against 2,3,3) has its clash on the edge drawn red.
- **Redrawn:** row r2. In the draft the three failed attempts flashed and vanished, so the row
  ended on three bare lists and the reader had to remember what had just happened. Each failed
  colour now stays on screen beside the list it is missing from.

## halls-condition — "What is Hall's condition, and why does it hold at once here?"

- **Answers it?** Yes, both halves. Row r2 states the condition in words with an example that
  meets it (five colours for three lists) and one that fails (one colour for two lists); row r3
  says why it cannot fail here: a group has at most m lists and one list already has m colours.
- **Shows something new?** Yes: the failing example, and the m-by-m grid where one row is
  enough for any group. The main video only names the condition.
- **Checked:** the statement named, `erdos-753--h1--h2`, is that the complement of the complete
  multipartite graph is m-choosable, so the cliques have m vertices and the lists m colours, as
  the clip says. The matching on the last frame takes each vertex's colour from its own list
  (2 from {1,2,3}, 3 from {2,3,4}, 1 from {1,4,5}).
- **Redrawn:** nothing.

## why-random — "Why deal the colours at random and not just in order?"

- **Answers it?** Yes. A fixed rule is shown losing to a list chosen against it, which is the
  reason; then the order of events (lists first, dealing after) and what "random" is doing: it
  counts.
- **Shows something new?** Yes, and this is the most interesting of the five: the adversary's
  list for the rule "colour c to class c mod 3", and the strip of all dealings where two
  different sets of lists leave two different survivors.
- **Checked:** the vertex sits in the class of residue 0 and its list {1,4,7,10} is all of
  residue 1, so the rule leaves it nothing. The count is the one `erdos-753--h1--h1--h3` proves.
- **Redrawn:** nothing.

## counting-maps — "Lean counts maps instead of using probability. Is that really the same proof?"

- **Answers it?** Yes: a chance under a uniform choice from finitely many dealings is a
  fraction of them, so "probability below one" and "fewer bad maps than maps" are one
  inequality read two ways. The last frame labels the same formula both ways.
- **Shows something new?** Yes: the count itself. For one vertex the bad dealings number
  (r-1)^k r^(N-k); summed over rm vertices and compared with r^N, the common factor cancels to
  rm (r-1)^k < r^k. The main video says only that Lean counts.
- **Checked:** rm (r-1)^k < r^k is rm (1 - 1/r)^k < 1, which holds once k > r log(rm): case
  one's hypothesis in the Lean statement.
- **Redrawn:** nothing. The least visual of the five, and the plainest; the question is a
  plain one.

## why-halve — "Why isn't case one enough? Why halve at all?"

- **Answers it?** Yes, with a number. A thousand classes of size two: case one asks for more
  than 7,600 colours (1000 ln 2000 ≈ 7601), and a thousand are known to be enough (Erdős, Rubin
  and Taylor, as the paper quotes). Then what halving does about it, and when it stops.
- **Shows something new?** Yes: the two growth curves parting where the classes outnumber the
  class size, the example's two bars, and the staircase down to where case one wastes nothing.
- **Checked:** case one's Lean statement is `r * log(r*m) < k → IsChoosable …`; the goal is
  of order r log m; the two agree up to a factor of two when r ≤ m.
- **Redrawn:** row r1's words. The draft said case one's price "grows with the total number of
  vertices" and the goal's "only with the size of a single class". Both prices carry the factor
  r, so that is true only per class; the line now says "per class".

## The final renders, and what the review did not do

After the two redraws all five were rendered at final quality (1080p; 33.7 to 45.7 seconds, 1.9
to 2.9 MB each; no layout or timing warning in any report) and read again as a frame every
three seconds, so the motion between a row's first and last frame was seen too: nothing
overlaps, nothing leaves the frame, and each row's picture arrives while its line is spoken.

The clips were read as frames and timings, by the lead who wrote their scripts; the sound was
not listened to (the voice is the main video's, from the same words the captions carry).
Nobody else has watched them, and none is signed: the page says "Not signed. It may be wrong."
beside each.
