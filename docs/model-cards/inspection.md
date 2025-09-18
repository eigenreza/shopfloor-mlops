# Model card: visual inspection

## Purpose

Mark product images that may show a defect and show where, so that clearly good parts pass, clearly defective parts are rejected and borderline parts go to a person.

## Model

Patch-based anomaly detector (PatchCore style): ResNet-18 features (ImageNet weights) from blocks 2 and 3, a fixed random projection to 128 numbers, a coreset memory bank of 4,000 patch vectors per product from good images, nearest-neighbour patch scores, a smoothed heatmap. One ONNX detector for all products and one bank file per product. Registered as `inspection_model`, alias `champion`.

Input: an RGB image, resized to 256 by 256. Output: an image score (higher means more likely defective) and a 256 by 256 heatmap.

## Data

VisA (Amazon Science, CC BY 4.0): products pcb1, capsules and cashew, the dataset's one-class split. 20% of the good training images are held out for calibration.

## Thresholds

Conformal thresholds for three settings: at most 10, 5 or 1 in 100 good parts rejected, for good parts like the calibration parts. A setting that the calibration set is too small to support is shown unavailable with the reason.

## Evaluation

Image AUROC, pixel AUPRO to a false-positive rate of 30%, and per setting the share of good parts rejected and of defects passed, with 95% intervals over images; a larger reference version shows what the compact model gives up. Results: [README](../../README.md#visual-inspection) and `results/inspection/`.

## Intended use

Pre-sorting of parts with a person reviewing borderline images.

## Out of scope

Final release decisions for safety-critical parts without human review; products the model was not built for.
