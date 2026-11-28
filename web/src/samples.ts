import { parse } from "yaml";

import type { VendorRequestDraft } from "./types";

// The ten fictional vendor packs from data/vendors, bundled at build time so a
// demo can start from a realistic request in one click.

export interface Sample {
  id: string;
  request: VendorRequestDraft;
  contract: string;
  securitySummary: string;
}

const requests = import.meta.glob<string>("../../data/vendors/*/request.yaml", { query: "?raw", import: "default", eager: true });
const contracts = import.meta.glob<string>("../../data/vendors/*/contract.md", { query: "?raw", import: "default", eager: true });
const summaries = import.meta.glob<string>("../../data/vendors/*/security.md", { query: "?raw", import: "default", eager: true });

export const SAMPLES: Sample[] = Object.entries(requests)
  .map(([path, raw]) => {
    const dir = path.slice(0, path.lastIndexOf("/"));
    const { requester: _requester, ...fields } = parse(raw) as VendorRequestDraft & { requester: string };
    return {
      id: dir.slice(dir.lastIndexOf("/") + 1),
      request: { ...fields, vendor_url: fields.vendor_url ?? null, annual_cost: String(fields.annual_cost) },
      contract: contracts[`${dir}/contract.md`] ?? "",
      securitySummary: summaries[`${dir}/security.md`] ?? "",
    };
  })
  .sort((a, b) => a.request.vendor_name.localeCompare(b.request.vendor_name));
