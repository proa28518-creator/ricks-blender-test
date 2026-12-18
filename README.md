# ricks-blender-test

10-second GitHub Actions render test for the Rick's Clips performance skill
(`ricks-blender-performance-skill/scripts/blender_template.py`).

- Workflow: `.github/workflows/render-test.yml` (dispatch, inputs: end_frame, percent)
- Renders Blender 4.2 EEVEE headless (software Vulkan), encodes MP4, runs
  `scripts/measure_video.py` QC, publishes results to the `renders` branch.
