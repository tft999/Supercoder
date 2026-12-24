export type Row = Record<string, any>;
export function api(path: string, data?: Row) {
  return request(
    path.startsWith("/auth") ? path : "/desk" + path,
    data,
    undefined,
    true,
  );
}

export async function request(
  path: string,
  data?: Row,
  method = data ? "POST" : "GET",
  desk = false,
) {
  const token = sessionStorage.token;
  const r = await fetch(path, {
    method,
    headers: {
      "Content-Type": "application/json",
      Authorization: "Bearer " + (token || ""),
    },
    body: JSON.stringify(data),
  });
  const j = await r.json().catch(() => (desk ? null : {}));
  if (!r.ok) {
    if (r.status === 401 && token && sessionStorage.token === token) {
      if (desk) sessionStorage.removeItem("token");
      else sessionStorage.clear();
      location.reload();
    }
    const message =
      typeof j?.detail === "string"
        ? j.detail
        : j?.detail?.[0]?.msg ||
          (desk ? "请求失败，请检查服务和输入" : "请求失败 " + r.status);
    throw Object.assign(new Error(message), { status: r.status });
  }
  return j;
}
