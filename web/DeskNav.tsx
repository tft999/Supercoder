import { manages } from "./ReviewCenter";
import { useEffect, useRef, useState } from "react";
import {
  Boxes,
  House,
  Search,
  Inbox,
  UserRound,
  Users,
  Store,
  ShieldCheck,
  SlidersHorizontal,
  Menu,
  X,
  LogOut,
  ChevronRight,
  type LucideIcon,
} from "lucide-react";
import { api, type Row } from "./deskApi";
import "./deskNav.css";

export function DeskNav({
  state,
  view,
  space,
  current,
}: {
  state: Row;
  view: string;
  space?: Row;
  current: Row;
}) {
  const drawer = useRef<HTMLDialogElement>(null);
  const [mobile, setMobile] = useState(
    () => matchMedia("(max-width: 760px)").matches,
  );
  useEffect(() => {
    const media = matchMedia("(max-width: 760px)");
    const resize = () => setMobile(media.matches);
    media.addEventListener("change", resize);
    return () => media.removeEventListener("change", resize);
  }, []);
  const shared = state.spaces.filter((s: Row) => s.kind === "shared");
  const active = ["lib", "team", "space"].includes(view)
    ? space?.kind === "personal"
      ? "personal"
      : "spaces"
    : ((
        {
          outputs: "personal",
          skills: "personal",
          tools: "environments",
          feedback: "todo",
          resources: "market",
          teams: "spaces",
        } as Record<string, string>
      )[view] ?? view);
  function link(key: string, name: string, Icon: LucideIcon, count = 0) {
    return (
      <a href={"#" + key} aria-current={active === key ? "page" : undefined}>
        <Icon />
        {name}
        {count > 0 && <b>{count}</b>}
      </a>
    );
  }
  const logo = (
    <div className="brand">
      <Boxes />
      Supercoder
    </div>
  );
  const content = (
    <div
      className="dn-content"
      onClick={(e) => {
        if ((e.target as Element).closest("a")) drawer.current?.close();
      }}
    >
      <div className="line">
        {logo}
        {mobile && (
          <button aria-label="关闭导航" onClick={() => drawer.current?.close()}>
            <X />
          </button>
        )}
      </div>
      <div role="navigation" aria-label="主要导航">
        {link("", "工作台", House)}
        {link("search", "全局搜索", Search)}
        {link("todo", "待办", Inbox)}
        <div className="dn-label">工作与协作</div>
        {link("personal", "我的空间", UserRound, state.skill_updates)}
        {link("environments", "工作环境", SlidersHorizontal)}
        {link("spaces", "共享空间", Users, state.inbox.length)}
        {state.catalog_enabled &&
          link("market", "资源市场", Store, state.market_pending)}
        {!mobile && manages(state) && link("reviews", "审核中心", ShieldCheck)}
        {state.market_admin &&
          state.operations &&
          link("admin", "管理中心", mobile ? ShieldCheck : SlidersHorizontal)}
      </div>
      {shared.length > 0 && (
        <div role="navigation" aria-label="空间快捷访问">
          <div className="dn-label">空间快捷访问</div>
          {shared.slice(0, 5).map((s: Row) => (
            <a
              key={s.id}
              href={"#space/" + s.id + "/overview"}
              aria-current={
                active === "spaces" && space?.id === s.id
                  ? "location"
                  : undefined
              }
            >
              <span className="avatar">{s.name[0]}</span>
              {s.name}
            </a>
          ))}
          {shared.length > 5 && (
            <a href="#spaces">
              全部共享空间 <ChevronRight />
            </a>
          )}
        </div>
      )}
      <div className="dn-base">
        <a href={"#environments/" + current.id}>
          <span>
            <small>网页默认环境</small>
            {current.name}
          </span>
          <ChevronRight />
        </a>
        <div className="line">
          <strong>{state.user}</strong>
          <button
            aria-label="退出登录"
            title="退出登录"
            onClick={async () => {
              try {
                await api("/auth/logout", {});
              } finally {
                sessionStorage.removeItem("token");
                location.href = "/";
              }
            }}
          >
            <LogOut />
          </button>
        </div>
      </div>
    </div>
  );
  return mobile ? (
    <div className="dn-bar line">
      {logo}
      <button
        aria-label="打开导航"
        aria-haspopup="dialog"
        onClick={() => drawer.current?.showModal()}
      >
        <Menu />
      </button>
      <dialog ref={drawer} aria-label="站点导航" className="dn-drawer">
        {content}
      </dialog>
    </div>
  ) : (
    <aside className="dn-sidebar">{content}</aside>
  );
}
