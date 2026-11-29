# Data attribution

The raw data is not stored in this repository. `scripts/download_data.py` fetches it from the sources below.

## Elevation: Copernicus DEM GLO-30

© DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018, provided under COPERNICUS by the European Union and ESA; all rights reserved.

Produced using Copernicus DEM GLO-30 (ESA Copernicus programme), distributed under the Copernicus DEM GLO-30 licence
(free of charge, worldwide, for any purpose including commercial, with this attribution):
https://spacedata.copernicus.eu/collections/copernicus-digital-elevation-model
Data access: AWS Open Data, `s3://copernicus-dem-30m` (https://registry.opendata.aws/copernicus-dem/).

The terrain surface of every model in this repository is a modified (resampled, exaggerated, simplified) version of this DEM.

## Colours: Sentinel-2 cloudless 2020 by EOX

Contains modified Copernicus Sentinel data 2020.

Sentinel-2 cloudless - https://s2maps.eu by EOX IT Services GmbH (Contains modified Copernicus Sentinel data 2020).
The colour classes (rock, forest, subalpine, snow, lakes) painted on the models are derived from this imagery together
with the DEM. The imagery itself is not redistributed. Check the EOX terms for the imagery year you use: EOX publishes
the 2018 and later mosaics under CC BY-NC-SA 4.0.
