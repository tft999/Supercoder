import { api, type Row } from "./deskApi";

export function environmentChoice(item: Row, mode: string, version = 0) {
  return {
    resource_id: item.resource_id,
    revision: item.revision,
    expected: item.override,
    mode,
    version,
  };
}

// The server rechecks the exact preview inside the write transaction.
export async function previewChoice(endpoint: string, choice: Row) {
  const impact = await api(endpoint + "/preview", choice);
  return { ...choice, impact };
}
