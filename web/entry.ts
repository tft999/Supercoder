const query = new URLSearchParams(location.search);
if (
  location.port === "8031" ||
  query.has("legacy") ||
  query.has("tab") ||
  query.has("project")
) {
  import("./main");
} else {
  // A running pre-upgrade backend can still serve the newly built assets.
  fetch("/desk").then(
    (r) =>
      r.status === 404
        ? import("./main").then(() => {})
        : import("./Desk").then(() => {}),
    () => import("./Desk"),
  );
}
