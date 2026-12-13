# Live face overlay in the howdy-gtk Video tab

The Video tab used to be a plain camera preview. It now shows what Howdy's
recognition actually sees, so you can tell at a glance whether a face is found,
whether the lighting is good enough, and whether it matches an enrolled model.

**A match**: the face is recognised and the tag says who and how well.

![A match](images/video-tab-identity-confirmed.png)

**A face Howdy doesn't know**: tracked and scored, but not accepted.

![Unknown subject](images/video-tab-unknown-subject.png)

## What you see

- **Tracking brackets** around every detected face, with a faint outline and a
  centre crosshair. Cyan while tracking, green on a match, red for an unknown face.
  The boxes glide between detections instead of jumping.
- **Landmark points**: the five points Howdy's own shape predictor finds (eye
  corners and the base of the nose), joined by a thin web.
- **A readout tag** on a dark plate so it is legible on any background:
  who matched (`DAE51D  IDENTITY CONFIRMED`), which model, a match percentage and
  the raw distance. Faces are numbered only when several are in frame at once.
- **Every enrolled user is checked**, not just the one selected in the Models tab,
  so a second person is recognised under their own name. Anyone not enrolled
  shows as `UNKNOWN SUBJECT`; Howdy can only name people it has models for.
- **Side panel**: the matched model (`user / label`, score, distance) and the
  enrolled users with their model counts.
- **Status strip**: face count, result per face, a brightness meter (`Light:`)
  with a `Too dark` warning, and a `Recognition` switch.
- A scan line sweeps the video, and `SCANNING...` blinks when no face is found.

### The match percentage

The percentage is a readability aid, not a probability. It maps Howdy's own
decision rule onto a scale: distance 0 is 100%, the `certainty / 10` limit from
`config.ini` is 60% (the pass/fail line), and it falls to 0% at three times the
limit. 60% or higher means Howdy would accept the face.

### The Light meter

The same check `compare.py` uses to skip frames: the share of the frame that is
near-black, compared with `dark_threshold`. A full bar means well lit. When it
drops, `Too dark` appears, which is the answer to "why isn't it recognising me".

### The Recognition switch

Detection (where a face is) is cheap. Recognition (turning each face into a
128-number encoding and comparing it with every enrolled model) costs roughly
30 ms per face. Turning it off leaves only boxes and landmarks.

## How it works

`face_engine.py` wraps dlib with the same models, frame resize
(`video.max_height`), upsampling and distance threshold (`video.certainty / 10`)
as `compare.py`. The authentication path is not touched.

Camera reads and detection run on worker threads (`_Pipeline` in
`tab_video.py`), so the GTK main loop never waits on either; the redraw timer
just shows the newest frame and result. Frames go to the screen as raw RGB, with
no PNG encode/decode round trip.

## Requirements and fallbacks

No new dependencies: dlib, OpenCV, numpy and Cairo are already needed by Howdy
and howdy-gtk. If dlib or its data files are missing, the Video tab still works
as a plain preview and the status strip says `Face detection unavailable`.

## Tests

From `howdy-gtk/`: `python3 -m unittest discover tests`
(skipped when the dlib data files are not installed).
