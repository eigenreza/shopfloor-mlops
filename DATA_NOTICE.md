# Data notice

This project uses four public datasets and one public price service. They are not stored in this repository; scripts download them from their official sources. Only small excerpts are republished: a six-hour test fixture of MetroPT-3, and resized images of 36 VisA test images in the demo's gallery. Every licence below was verified on the dataset's own page or files.

## About the data

The compressor data comes from the air production unit of a metro train in Porto, used here as a stand-in for a factory's compressed-air unit, a common utility in plants. The product images come from a public inspection benchmark. The "plant" is the combination of the two, replayed on today's clock.

## MetroPT-3

- Source: UCI Machine Learning Repository, dataset 791, "MetroPT-3 Dataset", https://archive.ics.uci.edu/dataset/791/metropt+3+dataset, DOI 10.24432/C5VW3R.
- Creators: Narjes Davari, Bruno Veloso, Rita Ribeiro, João Gama.
- Licence: Creative Commons Attribution 4.0 International (CC BY 4.0), as stated on the dataset page.
- Use: training, threshold setting, the first untouched test, and the live replay.
- Changes: aggregated to one-minute values; failure windows typed from the dataset's failure table into `reference/failures.yaml`. The published table gives the maintenance time of the second failure as "30Apr at 12:00", before the failure itself; it is read as 30 May 12:00.
- Please cite:
  - Davari, N., Veloso, B., Ribeiro, R. P., Pereira, P. M., Gama, J. Predictive maintenance based on anomaly detection using deep learning for air production unit in the railway industry. 2021 IEEE 8th International Conference on Data Science and Advanced Analytics (DSAA), 1 to 10.
  - Veloso, B., Ribeiro, R. P., Gama, J., Pereira, P. M. The MetroPT dataset for predictive maintenance. Scientific Data 9, 764 (2022).

## MetroPT2

- Source: Zenodo record 7766691, "MetroPT2: A Benchmark dataset for predictive maintenance", https://zenodo.org/records/7766691, DOI 10.5281/zenodo.7766691.
- Creators: Bruno Veloso, João Gama, Rita Ribeiro, Pedro Pereira.
- Licence: Creative Commons Attribution 4.0 International (CC BY 4.0), as stated in the record.
- Use: the second untouched test, scored once with the frozen models and thresholds.
- Changes: reduced from 1 Hz to one sample per 10 seconds to match MetroPT-3, then aggregated to one-minute values. The flowmeter and GPS columns are not used.
- Please cite the papers listed for MetroPT-3 and: Barros, M., Veloso, B., Pereira, P. M., Ribeiro, R. P., Gama, J. Failure detection of an air production unit in the operational context. IoT Streams for Data-Driven Predictive Maintenance and IoT, Edge, and Mobile for Embedded Machine Learning, 61 to 74, Springer (2020).

## VisA (Visual Anomaly dataset)

- Source: Amazon Science, https://github.com/amazon-science/spot-diff, data hosted on Amazon S3.
- Licence: Creative Commons Attribution 4.0 International (CC BY 4.0), from the repository's `LICENSE-DATASET` file and README ("The data is released under the CC BY 4.0 license"). The repository's code is under Apache 2.0.
- Use: the product types pcb1, capsules and cashew, with the dataset's published one-class split.
- Changes: images resized to 256 by 256 pixels; gallery images republished with heatmaps drawn by this project's model.
- Please cite: Zou, Y., Jeong, J., Pemula, L., Zhang, D., Dabeer, O. SPot-the-Difference Self-Supervised Pre-training for Anomaly Detection and Segmentation. ECCV 2022.

## Steel Industry Energy Consumption (example load profile)

- Source: UCI Machine Learning Repository, dataset 851, "Steel Industry Energy Consumption", https://archive.ics.uci.edu/dataset/851/steel+industry+energy+consumption, DOI 10.24432/C52G8C.
- Creators: Sathishkumar V E, Changsun Shin, Yongyun Cho. Data from DAEWOO Steel Co. Ltd, Gwangyang, South Korea.
- Licence: Creative Commons Attribution 4.0 International (CC BY 4.0), as stated on the dataset page.
- Use: an example load profile for the energy extension, replayed on today's calendar with weekdays aligned. The plant is in another country than the electricity prices.

## Norwegian day-ahead electricity prices

- Source: the free price API of hvakosterstrommen.no (https://www.hvakosterstrommen.no/strompris-api), which republishes ENTSO-E day-ahead prices converted to NOK per kWh (without VAT) with Norges Bank exchange rates. Price area NO1 (Oslo).
- Terms: free for any use; the requested attribution "Strømpriser levert av Hva koster strømmen.no" is shown with a link on the Energy tab.

## Pretrained model weights

- The inspection model uses ResNet-18 weights trained on ImageNet, distributed with torchvision (BSD 3-Clause licence for torchvision).
