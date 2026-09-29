/** پنل دستیار هوشمند — چت استریمینگ + ورودی صوتی */
import { useCallback, useEffect, useRef, useState } from "react";
import { api, streamAgent, transcribeAudio } from "../api";
import { useApp } from "../store";
import { AgentMark, Icon } from "./Icon";
import { faNum } from "../utils/fa";
import type { AgentMessage } from "../types";

const SUGGESTIONS = [
  "ورود دستی فردا ساعت ۸:۳۰ ثبت کن",
  "برای فردا مرخصی روزانه درخواست بده",
  "امروز چه کارهایی باید انجام دهم؟",
  "کسر کار ۳۰ دقیقه با دلیل جلسه بیرون از شرکت بزن",
];

export function AgentPanel() {
  const { agentOpen, setAgentOpen, aiProvider, currentBoardId, refresh, toast, loadStats, reloadSettings } =
    useApp();
  const [messages, setMessages] = useState<AgentMessage[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [recording, setRecording] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [recSeconds, setRecSeconds] = useState(0);
  const listRef = useRef<HTMLDivElement>(null);
  const taRef = useRef<HTMLTextAreaElement>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const recTimer = useRef<number | null>(null);
  const recPhase = useRef<"idle" | "recording" | "transcribing">("idle");
  const historyLoaded = useRef(false);

  useEffect(() => {
    return () => {
      if (recTimer.current) window.clearInterval(recTimer.current);
      const rec = recorderRef.current;
      if (rec && rec.state !== "inactive") {
        rec.onstop = null;
        rec.stop();
      }
      rec?.stream.getTracks().forEach((t) => t.stop());
    };
  }, []);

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
      void reloadSettings();
    }
  };

  /* ── ضبط صدا: کلیک برای شروع، کلیک دوباره برای توقف و نوشتن متن در جعبه ── */
  const fitInput = () => {
    const ta = taRef.current;
    if (!ta) return;
    ta.style.height = "auto";
    ta.style.height = `${Math.min(ta.scrollHeight, 120)}px`;
    ta.focus();
  };

  const startRec = async () => {
    if (recPhase.current !== "idle") return;
    recPhase.current = "recording";
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mime = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"].find((t) =>
        MediaRecorder.isTypeSupported(t),
      );
      const rec = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
      chunksRef.current = [];
      rec.ondataavailable = (e) => {
        if (e.data.size) chunksRef.current.push(e.data);
      };
      recorderRef.current = rec;
      rec.start();
      setRecording(true);
      setRecSeconds(0);
      recTimer.current = window.setInterval(() => setRecSeconds((s) => s + 1), 1000);
    } catch {
      recPhase.current = "idle";
      toast("دسترسی به میکروفون داده نشد", "error");
    }
  };

  const stopRec = () => {
    const rec = recorderRef.current;
    if (recPhase.current !== "recording" || !rec) return;
    recPhase.current = "transcribing";
    setRecording(false);
    setTranscribing(true);
    if (recTimer.current) {
      window.clearInterval(recTimer.current);
      recTimer.current = null;
    }
    rec.onstop = async () => {
      const type = rec.mimeType || "audio/webm";
      const blob = new Blob(chunksRef.current, { type });
      rec.stream.getTracks().forEach((t) => t.stop());
      recorderRef.current = null;
      try {
        const text = (await transcribeAudio(blob)).trim();
        if (text) {
          setInput((prev) => (prev.trim() ? `${prev.trimEnd()} ${text}` : text));
          toast("متن صدا در جعبه نوشته شد");
          requestAnimationFrame(() => requestAnimationFrame(fitInput));
        } else {
          toast("متنی از صدا تشخیص داده نشد", "error");
        }
      } catch (e) {
        toast(e instanceof Error ? e.message : "خطا در تبدیل صدا", "error");
      } finally {
        recPhase.current = "idle";
        setTranscribing(false);
      }
    };
    if (rec.state !== "inactive") rec.stop();
  };

  const toggleRec = () => {
    if (recPhase.current === "transcribing") return;
    if (recPhase.current === "recording") stopRec();
    else void startRec();
  };

  const onKey = (e: React.KeyboardEvent) => {
    const phone = window.matchMedia("(max-width: 1023px)").matches;
    if (e.key === "Enter" && !e.shiftKey && !phone) {
      e.preventDefault();
      void send();
    }
  };

  const clearHistory = async () => {
    if (busy) return;
    try {
      await api.clearAgentHistory(currentBoardId);
      setMessages([]);
      toast("تاریخچه پاک شد");
    } catch (e) {
      toast(e instanceof Error ? e.message : "پاک نشد", "error");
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
        <button type="button" className="agent-clear" onClick={() => void clearHistory()} disabled={busy}>
          پاک کردن تاریخچه
        </button>
        <button className="icon-btn agent-close" onClick={() => setAgentOpen(false)} aria-label="بستن دستیار">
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
            <p>به فارسی دستور بدهید؛ تسک بسازید، ورود و خروج ثبت کنید، مرخصی بخواهید یا تنظیمات را عوض کنید.</p>
            <div className="agent-suggests">
              {SUGGESTIONS.map((s) => (
                <button key={s} className="agent-suggest" onClick={() => void send(s)}>
                  <AgentMark size={14} />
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
            در حال ضبط… {faNum(recSeconds)} ثانیه — دوباره بزنید تا متوقف شود
          </div>
        )}
        {transcribing && (
          <div className="rec-bar rec-bar-wait">در حال تبدیل صدا به متن…</div>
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
            type="button"
            className={`agent-mic ${recording ? "recording" : ""} ${transcribing ? "transcribing" : ""}`}
            title={recording ? "توقف ضبط" : "شروع ضبط صدا"}
            aria-label={recording ? "توقف ضبط" : "شروع ضبط صدا"}
            aria-pressed={recording}
            disabled={transcribing}
            onClick={toggleRec}
          >
            <Icon name={recording ? "stop" : "mic"} size={17} />
          </button>
          <button
            className="agent-send"
            onClick={() => void send()}
            disabled={!input.trim() || busy}
            aria-label="ارسال"
          >
            <Icon name="send" size={16} />
          </button>
        </div>
      </div>
    </aside>
  );
}
