# Visual inspection

## Data

VisA, three product types: printed circuit board (`pcb1`), capsules and cashew, chosen before training for clear defects and small images. The dataset's own one-class split: training uses good images only; the test split has good and defective images with pixel masks of the defects.

## Model

A patch-based anomaly detector in the style of PatchCore, small enough for a CPU and a browser:

1. A small pretrained CNN (ResNet-18 with ImageNet weights) cut after its third block gives a grid of 32 by 32 patch features for a 256 by 256 image; features of blocks 2 and 3 are combined and averaged over each 3 by 3 neighbourhood.
2. A fixed random projection reduces each patch to 128 numbers.
3. The memory bank is a coreset of 4,000 patch vectors from good training images, chosen by greedy farthest-point selection so it covers what "good" looks like.
4. A patch's score is its distance to the nearest vector in the bank; the image score is the highest patch score; the heatmap is the patch-score grid enlarged and smoothed.

The detector is exported to ONNX once for all products; each product has its own bank file. A larger reference version (no projection, a 10,000-vector bank) measures what the compact model gives up.

## Thresholds you can trust: conformal calibration

20% of the good training images (at least 50) are held out from the bank. For a target false-reject rate alpha and their n scores, the threshold is the k-th smallest score with k = ceil((n + 1)(1 - alpha)). For a new good part like the calibration parts, the chance of being rejected is then at most alpha. If k is larger than n, no threshold can promise alpha and the setting is shown unavailable with the reason.

| Strictness | Promise |
|---|---|
| Fewer misses | at most 10 in 100 good parts rejected |
| Balanced | at most 5 in 100 good parts rejected |
| Fewer false rejects | at most 1 in 100 good parts rejected (needs at least 99 calibration images) |

Images scored between the chosen setting's threshold and the neighbouring one go to a review queue ("Check by hand") instead of being passed or rejected automatically.

## Evaluation

On the test split: image AUROC, pixel-level AUPRO integrated to a false-positive rate of 30%, and at each setting the miss rate and the false-reject rate, each with a 95% bootstrap interval over images. Results are in the [README](../README.md#visual-inspection) and on the Inspection tab, generated from `results/inspection/`.

The promise holds for good parts that resemble the calibration parts. Where the dataset's test images differ from its training images, the observed false-reject rate can be higher than the promise; the site shows both.

## Serving

- In the browser with ONNX Runtime Web: the runtime and the model load only when a visitor uploads an image. Size per product: the detector and one bank.
- In the API on App Service F1 as a fallback, with the waking state while the service starts.
- The scheduled replay scores a small batch of test images every run and publishes the counts, which keeps the F1 CPU quota for visitors.

## Registry

Registered in MLflow as `inspection_model` with the alias `champion`; the detector, banks and thresholds are its artifacts.

## Model card

See [model card: inspection](model-cards/inspection.md).
