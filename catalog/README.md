# Global map of Local Climate Zones

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/local-climate-zones/catalog.json) · [Source repository](https://github.com/portolan-mirrors/local-climate-zones) · [Report a problem](https://github.com/portolan-mirrors/local-climate-zones/issues) · [Hosting repository](https://source.coop/portolan-mirrors/local-climate-zones)

Which parts of a city are compact high-rise, which are open low-rise, and where do the
natural surfaces begin? The global map of Local Climate Zones answers that for the land
between 60 S and 80 N at about 100 m, with the 17-zone typology of Stewart and Oke (2012).
The authors' readme says the typology was designed for urban heat island studies, and the
[paper](https://doi.org/10.5194/essd-14-3835-2022) presents the map as input for climate model development and climate-sensitive urban
planning (see
the collection's [Use and limits](lcz/README.md#use-and-limits)). Demuzere, Bechtel and co-authors at the Bochum Urban Climate Lab, Ruhr University
Bochum, made it ([Earth System Science Data, 2022](https://doi.org/10.5194/essd-14-3835-2022)) and publish it on
[Zenodo](https://zenodo.org/records/8419340).

This catalog mirrors version 3.0.0 (2023-10-08): the filtered
map, the raw map and the class probability, copied from Zenodo's GeoTIFFs to Cloud Optimized
GeoTIFFs, so a reader can sample a point or a city window over HTTP without the
12.04 GB download.

| Collection | Docs |
|---|---|
| [Global Local Climate Zones, 100 m (v3)](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/local-climate-zones/lcz/collection.json) | [README](lcz/README.md), [agent guide](lcz/AGENTS.md) |

## License

[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Cite: Demuzere, M., Kittner, J., Martilli, A., Mills, G., Moede, C., Stewart, I. D., van Vliet, J., and Bechtel, B.: A global map of local climate zones to support earth system modelling and urban-scale environmental science, Earth Syst. Sci. Data, 14, 3835-3873, https://doi.org/10.5194/essd-14-3835-2022, 2022.

## How this mirror stays current

The dataset is static: a new version is a new Zenodo version of the same concept
([10.5281/zenodo.6364593](https://doi.org/10.5281/zenodo.6364593)). A weekly GitHub Actions job asks
Zenodo for the newest version and the mirrored files' checksums, and opens an issue in the
[source repository](https://github.com/portolan-mirrors/local-climate-zones) when either changes; a maintainer then reruns the conversion.
