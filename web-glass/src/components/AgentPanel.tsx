/** پنل دستیار هوشمند — چت استریمینگ + ورودی صوتی */
import { useCallback, useEffect, useRef, useState } from "react";
import { api, streamAgent, transcribeAudio } from "../api";
import { useApp } from "../store";
import { Icon } from "./Icon";
import { faNum } from "../utils/fa";
import type { AgentMessage } from "../types";

const SUGGESTIONS = [
  "۵ تسک برای کمپین بازاریابی بساز",
  "امروز چه کارهایی باید انجام دهم؟",
  "تسک‌های فوری را نشان بده",
  "خلاصه پیشرفت این هفته چیست؟",
];

export function AgentPanel() {
  const { agentOpen, setAgentOpen, aiProvider, currentBoardId, refresh, toast, loadStats } =
    useApp();
  const [messages, setMessages] = useState<AgentMessage[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [recording, setRecording] = useState(false);
  const [recSeconds, setRecSeconds] = useState(0);
  const listRef = useRef<HTMLDivElement>(null);
  const taRef = useRef<HTMLTextAreaElement>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const recTimer = useRef<number | null>(null);
  const historyLoaded = useRef(false);

  const endRef = useRef<HTMLDivElement>(null);

  const scrollDown = useCallback(() => {
    const run = () => {
      const el = listRef.current;
      if (el) el.scrollTop = el.scrollHeight;
    };
    requestAnimationFrame(() => {
      run();
      requestAnimationFrame(run);
    });
  }, []);

  /* تاریخچه گفتگو */
  useEffect(() => {
    if (!agentOpen || historyLoaded.current) return;
    historyLoaded.current = true;
    api
      .agentHistory(currentBoardId)
      .then((rows) => {
        const msgs: AgentMessage[] = (rows || [])
          .map((r) => ({
            role: r.role === "user" ? ("user" as const) : ("assistant" as const),
            text: r.text || r.content || "",
          }))
          .filter((m) => m.text.trim());
        if (msgs.length) setMessages(msgs);
        else scrollDown();
      })
      .catch(() => {});
  }, [agentOpen, currentBoardId, scrollDown]);

  useEffect(() => {
    if (!agentOpen) return;
    scrollDown();
    const t1 = window.setTimeout(scrollDown, 40);
    const t2 = window.setTimeout(scrollDown, 220);
    return () => {
      window.clearTimeout(t1);
      window.clearTimeout(t2);
    };
  }, [agentOpen, messages, scrollDown]);

  const send = async (raw?: string) => {
    const msg = (raw ?? input).trim();
    if (!msg || busy) return;
    setInput("");
    if (taRef.current) taRef.current.style.height = "auto";
    setMessages((m) => [...m, { role: "user", text: msg }]);
    setBusy(true);
    setMessages((m) => [...m, { role: "assistant", text: "", streaming: true }]);
    try {
      await streamAgent(msg, currentBoardId, aiProvider, (full) => {
        setMessages((m) => {
          const copy = [...m];
          const last = copy[copy.length - 1];
          if (last?.role === "assistant") copy[copy.length - 1] = { ...last, text: full };
          return copy;
        });
        scrollDown();
      });
    } catch (e) {
      setMessages((m) => {
        const copy = [...m];
        const last = copy[copy.length - 1];
        if (last?.role === "assistant")
          copy[copy.length - 1] = {
            ...last,
            text: e instanceof Error ? e.message : "خطا در ارتباط با دستیار",
            error: true,
          };
        return copy;
      });
    } finally {
      setMessages((m) => {
        const copy = [...m];
        const last = copy[copy.length - 1];
        if (last?.streaming) copy[copy.length - 1] = { ...last, streaming: false };
        return copy;
      });
      setBusy(false);
      await refresh();
      void loadStats();
    }
  };

  /* ── ضبط صدا ── */
  const startRec = async () => {
    if (recording) return;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const rec = new MediaRecorder(stream, { mimeType: "audio/webm" });
      chunksRef.current = [];
      rec.ondataavailable = (e) => chunksRef.current.push(e.data);
      recorderRef.current = rec;
      rec.start();
      setRecording(true);
      setRecSeconds(0);
      recTimer.current = window.setInterval(() => setRecSeconds((s) => s + 1), 1000);
    } catch {
      toast("دسترسی به میکروفون داده نشد", "error");
    }
  };

  const stopRec = () => {
    if (!recording || !recorderRef.current) return;
    setRecording(false);
    if (recTimer.current) {
      window.clearInterval(recTimer.current);
      recTimer.current = null;
    }
    const rec = recorderRef.current;
    rec.onstop = async () => {
      const blob = new Blob(chunksRef.current, { type: "audio/webm" });
      rec.stream.getTracks().forEach((t) => t.stop());
      toast("در حال تبدیل صدا به متن…", "info");
      try {
        const text = await transcribeAudio(blob);
        if (text) {
          setInput(text);
          toast("صدا تشخیص داده شد");
          await send(text);
        } else {
          toast("متنی از صدا تشخیص داده نشد", "error");
        }
      } catch (e) {
        toast(e instanceof Error ? e.message : "خطا در تبدیل صدا", "error");
      }
    };
    rec.stop();
  };

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void send();
    }
  };

  const autogrow = () => {
    const ta = taRef.current;
    if (!ta) return;
    ta.style.height = "auto";
    ta.style.height = `${Math.min(ta.scrollHeight, 120)}px`;
  };

  if (!agentOpen) return null;

  return (
    <aside className="agent glass" aria-label="دستیار هوشمند" role="region">
      <div className="agent-head">
        <span className={`agent-orb ${busy ? "thinking" : ""}`} aria-hidden="true">
          <span className="agent-orb-core" />
        </span>
        <div className="agent-title">
          <b>دستیار هوشمند</b>
          <span className="agent-status">
            <span className="agent-status-dot" aria-hidden="true" />
            {busy
              ? "در حال فکر کردن…"
              : `آنلاین · ${aiProvider === "openai" ? "اوپن‌ای" : "دیپ‌سیک"}`}
          </span>
        </div>
        <button className="icon-btn" onClick={() => setAgentOpen(false)} aria-label="بستن دستیار">
          <Icon name="x" size={16} />
        </button>
      </div>

      <div className="agent-msgs" ref={listRef}>
        {messages.length === 0 && (
          <div className="agent-empty">
            <span className="agent-orb lg" aria-hidden="true">
              <span className="agent-orb-core" />
            </span>
            <h3>چه کمکی می‌توانم بکنم؟</h3>
            <p>به فارسی دستور بدهید؛ تسک بسازید، برنامه‌ریزی کنید یا از وضعیت تیم گزارش بگیرید.</p>
            <div className="agent-suggests">
              {SUGGESTIONS.map((s) => (
                <button key={s} className="agent-suggest" onClick={() => void send(s)}>
                  <Icon name="sparkles" size={14} />
                  {faNum(s)}
                </button>
              ))}
            </div>
          </div>
        )}
        {messages.map((m, i) => (
          <div
            key={i}
            className={`bubble ${m.role} ${m.streaming ? "streaming" : ""} ${m.error ? "error" : ""}`}
          >
            {m.role === "assistant" && (
              <span className="bubble-orb" aria-hidden="true" />
            )}
            <div className="bubble-body">
              {m.text ? (
                m.text.split("\n").map((line, j) => <p key={j}>{faNum(line) || " "}</p>)
              ) : (
                <span className="typing">
                  <i />
                  <i />
                  <i />
                </span>
              )}
              {m.streaming && m.text && <span className="cursor" />}
            </div>
          </div>
        ))}
        <div ref={endRef} className="agent-msgs-end" aria-hidden="true" />
      </div>

      <div className="agent-input">
        {recording && (
          <div className="rec-bar">
            <span className="rec-dot" />
            در حال ضبط… {faNum(recSeconds)} ثانیه — رها کنید تا ارسال شود
          </div>
        )}
        <div className="agent-input-row">
          <textarea
            ref={taRef}
            className="agent-ta"
            placeholder="پیام یا دستور شما…"
            rows={1}
            value={input}
            onChange={(e) => {
              setInput(e.target.value);
              autogrow();
            }}
            onKeyDown={onKey}
          />
          <button
            className={`agent-mic ${recording ? "recording" : ""}`}
            title="نگه دارید و صحبت کنید"
            aria-label="ورودی صوتی"
            onMouseDown={startRec}
            onMouseUp={stopRec}
            onMouseLeave={() => recording && stopRec()}
            onTouchStart={(e) => {
              e.preventDefault();
              void startRec();
            }}
            onTouchEnd={stopRec}
          >
            <Icon name="mic" size={17} />
          </button>
          <button
            className="agent-send"
            onClick={() => void send()}
            disabled={!input.trim() || busy}
            aria-label="ارسال"
          >
            <Icon name="send" size={16} flip />
          </button>
        </div>
      </div>
    </aside>
  );
}
