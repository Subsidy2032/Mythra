# The scene editor's options

What every field and button in the editor means: the window that "Edit the scene" (under a scene's player; "Preview the scene" until every shot has a video) and "Edit" (in a shot's row) open. How the editor is built is in `docs/client.md`, and what it saves is in `docs/api.md` (Editing by hand). This page is for someone using it.

The editor changes how a scene is put together from what's already made. Nothing in it calls a model: saving only puts the captions and the assembled scene out of date. The one exception is moving a lip-synced line, which needs that shot's lip sync again.

## A few things first

- **Times are in seconds.** Fields keep them to the millisecond; a drag moves in hundredths of a second (and catches on what's near, see below), and an arrow key by 0.1 s (1 s with Shift).
- **Dragging catches.** A block or an edge dragged to within a few pixels of a cut, another block's start or end, the scene's start or end, or the vertical line where the time stands stops exactly there, and a dashed line shows where. A block that's moved catches by its start or its end, whichever is nearer. Hold Ctrl (Cmd on a Mac) while dragging to put it close by without catching, or zoom in, since it's the distance on screen that counts. Arrow keys and typed times never catch, and nor does a shot's start edge: the shot still starts where it did and what follows moves, so use "Start here" to cut it at the time.
- **Two clocks.** A time "in the scene" counts from the scene's first frame, including any black held before the picture. A time "into the shot" counts from the start of that shot's clip, so a line or an effect stays with its picture when the shot is trimmed or moves.
- **Level is in dB, and it's relative.** 0 dB leaves a sound at the level the mix gives it: lines at full level, effects 3 dB under them, music 12 dB under, ambience 20 dB under. Each +6 dB doubles a sound's strength and each −6 dB halves it; about 10 dB sounds twice or half as loud. A level goes from −40 dB (close to silent) to +12 dB, kept to a tenth of a dB.
- **Only the balance between sounds matters.** After mixing, the whole scene is brought to the project's loudness standard. Raising every sound by the same amount changes nothing; raising one against the others does.
- **Music drops under lines by itself.** It goes down 10 dB while a line is spoken, taking a quarter of a second to get there and back. That isn't an option yet. Ambience and effects don't drop.
- **An empty field** in the music's or ambience's panel means "follow the picture", and shows in gray the value that's in effect. Other fields are never empty.
- **What's edited about a shot belongs to its video take.** Everything set for a shot (what's cut off it, where its line starts and how loud it is, and where each of its sound effects starts, what's cut off it, its fade, its level and whether it's removed) is kept for the video take on screen, since it's timed to that take's picture. Choosing or making another video take plays the shot as the script plans it, and choosing the first again brings its edit back. A lip-synced shot's edit belongs to the video its lip sync was made from, so making lip sync again from the same video keeps it. A new take of the voice or of an effect's sound keeps the shot's edit. Before a shot's video is made there's nothing for an edit to belong to, so its fields can't be changed yet. Transitions, how the scene opens and ends, the music, the ambience and the end card belong to the scene, whatever takes it plays.
- **The script plans the times.** Where a line or an effect starts in the script is where every video take starts from. Moving it in the editor changes it for one take only and leaves the script as it is; the script editor changes the plan.
- **The preview** plays the draft from the scene's own files, mixed in the browser. It isn't brought to the project's loudness, so the finished scene can be louder or quieter overall; the balance and the timing are what to judge by.

## Before the videos are made

Videos cost the most, so a scene can be watched before they're made (what filmmakers call an animatic), and its script fixed while that's still cheap. "Preview the scene" opens this window, which plays what there is, and says at its foot what's missing:

- **What stands in for a clip.** A shot without a video is shown by its keyframe, and one without a keyframe by what the script says happens in it, on black. Clips that are made play among them, and one that still waits for its lip sync plays as it was made. Lines, effects, music and ambience that aren't made yet are silent, and their blocks dashed.
- **What's out of date.** After the script is changed, what was made from it before is still shown and played, such as a line's old voice under its new words, and named as out of date. Make it again before going by the timing: a new voice can be longer, and its shot with it.
- **How long a shot runs.** As long as the clip that will be asked for: the shortest the video model makes that fits the shot's line and the seconds its script plans. A line's length is known once its voice is made, or made again after the line was changed, so until then its shot can still get longer.
- **What to make first.** The voices, keyframes, effects, ambience and music don't wait for the videos. "Run scene" on the scene's page makes them all at once: keep "Everything but the videos", which is chosen when it asks what to make (it doesn't ask, and makes no videos, while every shot waits for reference images), and run the scene again for the videos once it plays as it should. Or make them step by step, each with its ▶, which asks first when that costs, the voices first. Sounds the workflow makes with the picture come only with the videos.
- **What can be set already.** Transitions, how the scene opens and ends, the music, the ambience and the end card. How long a shot runs and when its line and effects start are the script's until it has a video: change them in the script editor.

## The scene (nothing selected)

How the scene opens and ends. These are the same values as "Change how it opens and ends" under the scene's player. With something selected, "← How the scene opens and ends" beside its title comes back here.

| Option | What it does | Range |
| --- | --- | --- |
| Black before | Black held before the picture starts. It adds to the scene's length and is silent. | 0 to 5 s |
| Fade in | The first shot fades in from black over this long. It doesn't add length. The music and ambience fade in with it, unless they have a fade of their own. | 0 to 3 s, and at most half of the first shot |
| Fade out | The last shot fades out to black over this long, and the music and ambience with it. A new scene has 1 s. | 0 to 3 s, and at most half of the last shot |
| Black after | Black held after the picture ends, and after the end card when there is one. It adds to the scene's length and is silent. | 0 to 5 s |

"Add an end card…" (or "End card…" once there is one) opens the end card's options.

## The end card

A logo or a card shown at the end of the scene: one of the project's graphics, drawn over the scene as it is when the scene is put together, never made by a model (models garble logos and lettering). Select its block on the End card lane, or press "End card…" with nothing selected.

| Option | What it does | Range |
| --- | --- | --- |
| Graphic | Which of the project's graphics it shows. "Upload…" adds an image to the project's graphics (named after its file) and shows it. A PNG with a transparent background shows the picture, or the background, through it. | PNG, JPEG or WebP, up to 10 MB |
| Over the picture | How long before the picture ends it comes in, over the last shot. 0 brings it in as the picture ends. | 0 to what the last shot plays |
| After the picture | How long it's held after the picture ends, over its background. It adds to the scene's length. A new card has 3 s. | 0 to 10 s |
| Fade in | How long the graphic takes to appear. | 0 to 3 s |
| Fade out | How long the graphic, its background and whatever is under it take to fade to black at its end. At 0 the scene ends on it. | 0 to 3 s, and with the fade in, at most as long as it's shown |
| Size | How much of the frame the graphic is fitted into, keeping its shape: 100% fits the whole frame. | 10% to 100% |
| Position | Where it sits: the middle, a corner or the middle of an edge. Off the middle it keeps a margin from the frame's edges. | |
| Background | The colour behind it while it's held after the picture. The last shot fades out to this colour instead of to black. | |
| Remove | The scene ends without a card. The graphic stays in the project. | |

- **The two usual ways.** A card after the picture: Over 0, After 3 s. A logo over the end of the last shot: Over 3 s, After 0. Both together bring the logo in over the picture and hold it on its background.
- **The music and ambience play on under it**, when they go out with the picture, to the card's end. They fade out with the scene's fade out, or with the card's when it has one and is held after the picture.
- **Dragging.** The block's start edge changes "Over the picture" and its end edge "After the picture". "Start here" and "End here" do the same at the time the timeline stands at.
- **Fade out with no card held.** With After 0, the last shot fades out to black under the card as it would without one.

## A shot

Select a shot's block on the Shots lane, or open the shot's own editor, where its whole clip is shown with the cut-off parts hatched.

| Option | What it does | Range |
| --- | --- | --- |
| Cut from its start | Seconds left out of the start of the shot's clip. The shot starts further into its clip and plays for less, so the scene gets shorter and later shots move earlier. | From 0. A shot keeps at least 0.5 s |
| Cut from its end | Seconds left out of the end of the clip. | Same |

| Clip sound level | How loud the sound the clip was made with is, against the mix's: whatever the project's workflow makes with the picture (lines, sound effects, ambience). Only on shots whose clips have sound. | −40 to +12 dB |

A trim stops at the shot's line and at its effects, which have to stay in what's played: move them first (or remove them) to cut further. The clip itself isn't changed, so a trim can always be taken back. Dragging the block's edges does the same as the fields. A trim belongs to the video take it's made on: another take of the shot plays whole.

## Sound made with the clip

In a project whose workflow makes some of its sound with the picture (`docs/workflows.md`), each shot's clip has its own sound, shown on the Clip sound lane under the shot; selecting it selects the shot, whose panel has its level. Lines and effects the clip makes are on their lanes with a dotted border. They're part of the clip's sound, so they can't be moved, trimmed, leveled or removed on their own. To change one, change the script and make the video again. Edits such a line or effect had before are kept, unused, for when it's made on its own again.

A video model doesn't always say a line, or make an effect, when the script asks for it. So a dotted block shows where the clip is **marked** as having that sound, and moving it moves only the mark, never the sound. The mark is what the captions show, and music drops under a line where its line is marked. Until it's changed, the mark is where the script plans the sound: a line for as long as its words take to say, an effect for as long as the script plans it. Find the sound by ear (play around it, slowed down if needed) and by the Clip sound lane's waveform, then put the mark there.

| Option | What it does | Range |
| --- | --- | --- |
| Heard from, into the shot | When the clip starts saying the line, or making the effect, in seconds from the start of the shot's clip. | A line within what the shot plays; an effect starting within it |
| Heard for | How long it's heard. | From 0.1 s, to the end of what the shot plays for a line, or of the clip for an effect |
| Where the script plans it | Puts the mark back where the script plans the sound. | |

Dragging the block moves the mark, and dragging its edges moves its start or its end. "Start here" and "End here" move an edge to the playhead and keep the other one, so the mark gets shorter or longer; only from past its other edge do they move the whole mark there. A trim stops at the marks, as it does at lines and effects made on their own. A mark belongs to the video take it's made on, like every edit of a shot: another take of the shot starts from the script's plan again. Saving puts only the captions and the assembled scene out of date.

## A line

Select a line's block on the Lines lane. A line plays its whole recording; it can be moved but not shortened.

| Option | What it does | Range |
| --- | --- | --- |
| Starts, into the shot | When the line starts, in seconds from the start of the shot's clip. | Within what the shot plays, with room for the whole line |
| Level | How loud the line is against the mix's level for lines. | −40 to +12 dB |

- **A lip-synced line.** On a dialogue shot with lip sync, the mouth was made to move when the line was heard. Moving the line puts that shot's lip sync out of date, and making it again calls its model. The editor says so before saving, and then offers only "Save".
- **A line has to fit its clip.** A shot's clip is made long enough for its line where the script plans it. Moved here, the line has to end within the clip; moved further, it's refused when saving. To have a longer clip made, move it in the script editor.

## A sound effect

Select an effect's block on the Effects lane.

| Option | What it does | Range |
| --- | --- | --- |
| Starts, into the shot | When the effect starts, in seconds from the start of the shot's clip. | Within what the shot plays |
| Cut from its start | Seconds left out of the start of the effect's sound. Typed here, the effect still starts when it did, further into its sound. | From 0. An effect keeps at least 0.1 s |
| Cut from its end | Seconds left out of the end of its sound. | Same |
| Fade out | How long the effect takes to fade to silence at its end. At 0 it only gets the very short fade every sound has so it doesn't click, which is right for a sound that ends by itself; a cut-off end usually needs more, or it stops short. | 0 to 10 s |
| Level | How loud it is against the mix's level for effects. | −40 to +12 dB |

Dragging the block moves the effect. Dragging its end edge cuts its end. Dragging its start edge cuts its start and moves "Starts" by the same amount, so the rest of the sound stays where it was against the picture; that's the difference from typing in "Cut from its start". An effect may ring on past the end of its shot; only its start has to be inside it.

**Remove from the scene** (or Delete, or Backspace, with the effect selected) leaves the effect out of the scene and its captions. It stays on the Effects lane, faded and crossed out, and selecting it offers **Put it back**, which brings it back as it was set (its trims, fade and level are kept). It stays in the script with its sound, so the scene's page still shows it; to take it out of the script, delete it in the script editor. A removed effect doesn't hold back a trim of its shot, and the scene is put together without its sound: one that isn't made yet is skipped by a scene run until it's put back.

## The music and the ambience

Select the Music or the Ambience block. The music plays once; the ambience repeats for as long as its place lasts.

| Option | What it does | Left empty |
| --- | --- | --- |
| Comes in at | When it starts being heard, in seconds from the scene's start. | With the picture's first frame |
| Goes out at | When it stops being heard, in seconds from the scene's start. This is how the music is shortened. | With the picture's last frame, or when the end card held after it ends |
| Starts, into its file | How far into its own sound it starts playing: skips an intro, or slides the sound under the picture so a moment in it lands on a moment in the picture. For the ambience it comes round with the loop. | (never empty; 0 is from its beginning) |
| Fade in | How long it takes to come up to its level. | The scene's fade in, when it comes in with the picture; 1 s when "Comes in at" is set |
| Fade out | How long it takes to fade to silence. | The scene's fade out, when it goes out with the picture; 1 s when "Goes out at" is set |
| Level | How loud it is against the mix's level for music or ambience. | (never empty) |
| Reset | Puts it back under the whole picture, at the mix's level. | |

- **Fades go up to 10 s**, and a fade is never longer than what's heard.
- **Music shorter than its place** stops where its file ends, with only the short fade every sound has: "Fade out" applies where "Goes out at" (or the picture) ends it, not where it runs out. Set "Goes out at" before the file's end to give it a real fade.
- **Times you set stay put.** "Comes in at" and "Goes out at" are seconds from the scene's start, so trimming a shot afterwards doesn't move them. Left empty, they follow the picture whatever is trimmed.
- **Dragging.** The music's block moves it; dragged back to the picture's start, it follows the picture again. Dragged before the picture's start, its beginning is left behind ("Starts, into its file" grows). Its edges change when it comes in and goes out, with its sound staying where it is; its end dragged to where the picture, or the end card held after it, ends follows it again. The ambience fills its place whatever is done, so dragging its block slides its sound instead.

## A transition

Select the mark between two shots on the Shots lane. These are the same values as the storyboard's rows between shots.

| Option | What it does |
| --- | --- |
| Cut | Straight to the next shot. |
| Dissolve | The two shots blend into each other. They overlap for that long, so the scene gets shorter by it. |
| Fade through black | The shot fades out to black and the next fades in, half the time each. The length stays the same. |
| Over | How long a dissolve or a fade through black takes: 0.1 to 3 s. |

A transition takes at most half of each shot it touches, counting what a trimmed shot still plays, and a dissolve can't start before the line of the shot it leaves has ended. One that doesn't fit is refused when saving, with the reason.

## Start here and End here

Shown for a shot, a line, an effect, the music and the ambience. Each puts the start, or the end, of what's selected at the time the timeline stands at (the vertical line), and keeps its other edge where it is, so it gets shorter or longer. "Start here" and then "End here" set both. The keys are `[` and `]`. For a line or an effect the clip makes, they set its mark (see Sound made with the clip).

| Selected | The time is inside it | The time is outside it, on that edge's side | The time is past its other edge |
| --- | --- | --- | --- |
| Shot | What's before (or after) is cut off. | What was cut off there comes back, as much as the time is from the edge. | Nothing: a shot can't move. |
| Line | It moves to start (or end) there. | The same. | The same. |
| Effect | What's before (or after) is cut off; the rest stays where it is. | What was cut off there comes back. Past its sound's own start (or end), the sound comes with the edge, and when the whole sound is too short to reach the other edge, that edge gives way. | It moves to start (or end) there, as long as it was. |
| Music | What's before (or after) is cut off; the rest stays where it is. | What was cut off comes back, the same way as an effect's. | It moves to start (or end) there. |
| Ambience | It comes in (or goes out) there. | The same. | It moves to come in (or go out) there. |
| Mark of a sound the clip makes | It's marked from (or until) there. | The same. | The mark moves to start (or end) there. |

After "Start here" on a shot, the time moves to the shot's start, where that frame now is. A button that would change nothing can't be pressed.

## Playing and looking

| Control | What it does |
| --- | --- |
| Play / Pause | Plays the draft from the time the timeline stands at; at the end, from the start again. Space does the same. |
| Speed | Plays the preview at a quarter, half, the real speed, one and a half or twice, to look closely at a cut or a fade or to run through the scene. The sound plays at that speed too, so it's lower or higher. `<` and `>` step it down and up. It's only how the preview plays: the scene isn't changed. |
| The ruler | A click or a drag moves the time. With the focus on it, the arrow keys step it by 0.1 s (1 s with Shift), and Home and End go to either end. |
| Zoom | From the whole scene in view up to 240 pixels a second. Zoomed in, the timeline scrolls to keep the time in view. |
| With the scene's music and ambience | Only in a shot's editor: also plays the scene's music and ambience under the shot. Off, the shot's own line and effects are heard alone. |
| Undo / Redo | Ctrl+Z and Ctrl+Shift+Z. A whole drag, or everything typed into one field, is one step. |

## Saving

| Button | What it does |
| --- | --- |
| Save | Saves the edit and closes the editor. The captions and the assembled scene go out of date; "Put it together again" on the scene's page makes them. |
| Save and put together | Saves, then queues the captions and the scene. Offered when everything else of the scene is made and no lip-synced line was moved. |
| Cancel, ×, Escape | Closes the editor. With changes, it asks first. |

Saving waits while one of the project's jobs runs. An edit the scene can't be put together with is refused with the reason, and the editor stays open with the draft as it was.
