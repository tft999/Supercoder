import { useEffect, useRef } from "react";
import { CheckCircle2, X } from "lucide-react";
import "./deskFeedback.css";

export function useSheet(opener?: Element | null) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const node = ref.current!;
    const trigger = opener ?? document.activeElement;
    node.showModal();
    return () => {
      node.close();
      if (
        matchMedia("(min-width: 761px)").matches &&
        trigger instanceof HTMLElement &&
        trigger.isConnected &&
        document.activeElement === document.body
      )
        trigger.focus({ preventScroll: true });
    };
  }, [opener]);
  return ref;
}

export function SavedNotice({
  message,
  dismiss,
}: {
  message: string;
  dismiss: () => void;
}) {
  return (
    <div className="desk-saved" role="status">
      <CheckCircle2 size={18} />
      {message}
      <button type="button" aria-label="关闭操作提示" onClick={dismiss}>
        <X size={16} />
      </button>
    </div>
  );
}
