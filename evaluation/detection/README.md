# Detection evaluation set

`manifest.json` holds the labels of 70 photos of COCO val2017: 1,093 objects with their boxes as
fractions of the photo. People and "crowd" regions are left out, because FindBack never reports
people as objects. `reports/` holds the results of five settings, made on 2026-12-23 with
`findback_backend.tools.evaluate_detector`.

**Selection.** Photos with 6 to 25 belongings (bags, bottles, phones, books and similar) of at least
three kinds, in order of their COCO number, then every n-th one to get 70. They were chosen before
any result was seen, and they are harder than a photo of one lost item.

**Source.** COCO annotations by the COCO Consortium, Lin et al. 2014, <https://cocodataset.org>, under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Changed: a selection, boxes as
fractions. The photos are not in this repository, because each has its own Flickr licence.
`docs/detector_evaluation.md` shows how to download them and repeat the measurement.
