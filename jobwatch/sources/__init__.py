from . import apis, html_sources, usajobs, workday

ADAPTERS = {
    "workday": workday.fetch,
    "smartrecruiters": apis.smartrecruiters,
    "greenhouse": apis.greenhouse,
    "lever": apis.lever,
    "breezy": apis.breezy,
    "oracle": apis.oracle,
    "ultipro": apis.ultipro,
    "successfactors": html_sources.successfactors,
    "radancy": html_sources.radancy,
    "icims": html_sources.icims,
    "governmentjobs": html_sources.governmentjobs,
    "governmentjobs_search": html_sources.governmentjobs_search,
    "electric_coop": html_sources.electric_coop,
    "directemployers_rss": html_sources.directemployers_rss,
    "generic": html_sources.generic,
    "usajobs": usajobs.usajobs,
}

# Search terms sent to boards that support keyword search (results are filtered afterwards).
QUERIES = ["operator", "dispatcher", "reliability coordinator", "control center"]
