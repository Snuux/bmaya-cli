---
name: bmaya-craft
description: The order of work for 3D modelling in Maya with `bmaya` that keeps a result from being sent back - what to write down before the first edit, how to check every version, what to do before showing it and after "not that". Use together with the bmaya skill whenever a shape, a retopology, a rig, a skin, clothes or a pose is made, improved or repaired, and when the user says the result looks wrong ("сделай ретопологию", "поправь форму", "заригай", "заскинь", "не то", "вот плохие места"). Not for scene bookkeeping, exports or a single exact edit.
---

# Work that is not sent back

Most returned work had one cause: the agent's own check had already named the bad place, and it was listed as a weak spot instead of being mended. This page is the order that prevents it. `bmaya guide` says how each command works.

## Before the first edit

1. Keep the source. Leave the user's mesh untouched and hidden or in its own file, and work on a copy. It is what every version is compared with, never the previous version.
2. Look at it: `bmaya views SRC --style clay -o src.png`, and close up with `--fit ZONE` where the work will be.
3. Write down two to four things that must stay true, in words that can be checked: "flat facets on the thigh stay flat", "the silhouette from the side", "the parts cut into each other on purpose". The shape is the user's decision: no check of yours is a reason to cut it away.
4. Find the first step where it went wrong, if you repair somebody's work. A bad base (wrong loops, a source smoothed too early, joints beside the bones) is rebuilt, not patched on top.
5. Know what was broken before you came: `bmaya audit SRC` and a `zebra` sheet of the source. Mend what lies in your way or shows in the result, and say so; list the rest in one line, it is not your defect.
6. A wish about the whole ("make him a warrior", "softer", "older") lets you change what must follow for it to look whole: a neck after broader shoulders. Say what else you changed. What was not asked and does not follow is a question at the end, not a change.
7. Take the topic for the job: `bmaya guide model` (retopology, shapes), `wrap`, `skin`, `bones`, `anim` (rigs, motion).

## While you work

- One defect, one guess at its cause, one change, one check. Then the next.
- From large to small: silhouette and proportions, then big forms, then loops, then small forms. Do not mend a finger while the arm is off.
- After every change `bmaya diff NAME` against its `--mark`: only what you meant to move has moved. `remesh`, `reduce` and `cleanup` set that mark anew, so the source stays a mesh of its own. If a number got worse, `bmaya undo` and think, do not go on and tidy up later.
- Parts that touch (a sleeve and an arm, a lid and an eye) are found and named, not pushed apart vertex by vertex until the numbers are quiet.
- Show a rough draft early, beside the source. An hour of silent work in a wrong direction is an hour lost.

## Check the way it will be judged

| The work | Check |
|---|---|
| a shape, a retopology | `bmaya views NEW --compare SRC --style clay -o both.png`, `bmaya audit NEW` |
| shading, reflections | `bmaya views NEW --compare SRC --style zebra -o zebra.png`, on this version, not an earlier one |
| edge flow | `bmaya views NEW --style wire -o wire.png`, `bmaya topo NEW` |
| a skin | `bmaya skin NAME --bend`, then `--against` the file saved before the edit |
| a rig | `bmaya rig ROOT --limits -o limits.png`: finished clips prove nothing; `bmaya diff --against before.npz` compares the skin of two scenes, not only the joints |
| motion | `bmaya motion ROOT --clip NAME -o clip.png` |
| a file for the engine | `bmaya inspect FILE` |

- Look at the worst place, not the mean. A mean hides a wrist that sits 3 mm deep. The reply names the worst place first: go there with `--fit`.
- Look from sides you did not work from, and close up where trouble lives: fingers, armpits, groin, eyelids, lips, ears, the backs of knees.
- Check all sides, controls and clips, or say how many you checked out of how many.
- Never loosen a limit to pass. A limit that is wrong is a question to the user.

## Before you show it

1. Run the checks of the table on the very last version, beside the source.
2. A place your check named is mended first. A list of weak spots is not a delivery.
3. It cannot be mended: say so in the first line, with the place and a picture of it. Never leave it for the user to find, and never call a number small if it is the worst one.
4. Go through what you wrote down before the first edit, one by one.
5. Wait for every check you started, including somebody else's, before you send anything.
6. Say what the user opens and how: the file, the frame, how to get back to the bind pose.

## After "not that"

- Look at the exact place in the user's picture or words, from the same side, before you change anything. Say what you see there.
- Ask yourself which of the things that had to stay true was broken, and at which version.
- After the second "not that" about the same thing stop and ask for a reference picture. Do not send a third guess.
- Do not redo what was accepted.
