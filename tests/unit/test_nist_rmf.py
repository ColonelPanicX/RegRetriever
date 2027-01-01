"""NIST RMF set: the guide filter and its copy of the core publications. No network."""

from __future__ import annotations

import pytest

from regretriever.catalog import _load_bundled
from regretriever.downloaders import nist_rmf

MEDIA = "https://csrc.nist.gov/CSRC/media/Projects/risk-management/"


@pytest.mark.unit
def test_keeps_guides_not_logos_or_the_repeating_zip():
    docs = _load_bundled().framework("nist-rmf").documents
    guides = [d for d in docs if d.section == "Quick start guides"]
    assert len(guides) == 11 and all(nist_rmf.keep(d.url, "") for d in guides)
    assert not nist_rmf.keep(MEDIA + "images-media/RMF%20Logos/NIST%20RMF%20Graphic.png", "")
    assert not nist_rmf.keep(MEDIA + "documents/Additional%20Resources/FAQs.zip", "")
    assert not nist_rmf.keep(MEDIA + "800-53%20Downloads/800-53r4/800-53-rev4-controls.pdf", "")


@pytest.mark.unit
def test_core_publications_stay_in_step_with_the_nist_final_list():
    catalog = _load_bundled()
    finals = {d.filename: d.url for d in catalog.framework("nist-finals").documents}
    core = [d for d in catalog.framework("nist-rmf").documents if d.section == "Core publications"]
    assert len(core) == 13
    assert [d.filename for d in core if finals.get(d.filename) != d.url] == []
