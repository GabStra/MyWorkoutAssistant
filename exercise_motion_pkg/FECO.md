# FECO bilateral contact (local noncommercial use)

Native, video-bound fitting requires FECO evidence for both feet. This is
independent of whether the optional visual review below asks for extra
samples. A missing model, unmatched source, or wholly unobserved side is
an explicit error. Retained predictions must match the source, pose clock
and model. Cached skeletons without a bilateral receipt need refitting,
not a new reconstruction.

The physical path retains regional counts. Continuous heel, sole and toe
coverage can supply a full-sole constraint. On a stationary supported
symmetric movement, an ambiguous side can be inferred separately when
its own evidence supports that interpretation. This is not a second
observed contact. FECO does not measure world height: the fitted native
shoe supplies a candidate floor if none is known. Playback tests both
edges of the heel, midsole and forefoot at interpolated samples against
that plane. A contact prediction alone does not establish a world-space
anchor. Partial episodes retain the existing time-resolved contact policy.

## Optional additional source review

The source contact timeline uses FECO only when it already has a foot review,
the exact video and pose hashes agree, and the pose uses the video-zero clock.
It preserves the original review samples. A region labeled as touching by the
patch classifier but predicted below half its vertices on adjacent frames
can nominate one additional image per side. This is a sampling heuristic, not
a probability or an anchor. The visual reviewer receives the image without
the predicted verdict. Existing material, motion and playback checks still apply.

Set MWA_FECO_HOME to the isolated FECO checkout, or put its absolute path on
one line in the ignored models/feco-home.txt. An empty environment override
disables the local setting. Without either setting native source-bound fitting reports unavailable FECO.
Use the normal generation commands. Do not bundle the assets with the app.

Tested with dqj5182/FECO_RELEASE at 3a84b489197ef5de31e321e75d68623fb02fb423
(CC BY-NC 4.0), official feco-checkpoints and feco-data (CC BY-NC-SA 4.0).
The checkout needs its own env interpreter, official CVPR2026 ViT-B checkpoint
as b.ckpt and demo data/base_data/foot_data containing the two J_regressor
arrays and foot_vert_segmentation.json. See https://github.com/dqj5182/FECO_RELEASE.
The generator imports neither Torch nor FECO for this step. The subprocess
uses the shared GPU budget or CPU and writes source/pose-bound receipts to
review-cache in the FECO checkout. Each non-null row holds the packed 265-bit
mask (hex, MSB first, zero padded) and regional counts. Left crops are mirrored
into the model's right-foot orientation. Missing observations remain null.
Review steps distinguish feco_dense_inference, feco_dense_cache_hit,
feco_regional_review_added and feco_unavailable (baseline review retained; not a fit waiver).
