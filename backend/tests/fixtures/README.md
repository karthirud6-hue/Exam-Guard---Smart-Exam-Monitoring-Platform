# Test fixtures

`face_astronaut.jpg` is the standard "astronaut" test image (NASA portrait of
Eileen Collins, public domain), as shipped with scikit-image, resized to the
320 px width the live stream uses. It contains one real face and a background
shape that Haar Cascade mistakes for a face, which the tests use to check the
false-face filter and the eye/gaze estimation.
