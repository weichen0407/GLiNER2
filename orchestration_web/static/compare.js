"use strict";

const EUREKA_EVENT_NAMES = {
  connection: "连接已建立",
  connection_success: "连接已建立",
  session_start: "会话开始",
  update_title: "更新会话标题",
  llm_streaming_started: "模型开始生成",
  final_answer_started: "开始生成回复",
  tool_call: "调用工具",
  tool_result: "工具结果",
  subagent_task: "子任务",
  answer_complete: "回复生成完毕",
  recommend_complete: "后续建议生成完毕",
  waiting_for_input: "等待输入",
  interruption_requested: "已请求中断",
  stop_ack: "Eureka 已接收停止请求",
  completion: "执行完成",
  error: "执行出错",
};

class EurekaComparison {
  constructor(notify) {
    this.notify = notify;
    this.toggle = element("compare-toggle");
    this.stopButton = element("eureka-stop");
    this.events = element("eureka-events");
    this.answer = element("eureka-answer");
    this.available = false;
    this.enabled = false;
    this.run = null;
    this.toggle.addEventListener("click", () => {
      this.enabled = !this.enabled;
      this.toggle.setAttribute("aria-pressed", String(this.enabled));
      this.toggle.textContent = this.enabled ? "关闭对比" : "对比 Eureka";
      element("eureka-pane").hidden = !this.enabled;
      element("gliner-pane-title").hidden = !this.enabled;
      element("result-panes").classList.toggle("comparing", this.enabled);
      if (!this.enabled) {
        this.run = null;
        this.reset();
      }
      this.notify();
    });
    this.stopButton.addEventListener("click", () => this.stop());
  }

  get active() {
    return this.run?.active === true;
  }

  updateControls(localBusy, historyLength) {
    this.toggle.disabled = (!this.available && !this.enabled) || localBusy || this.active;
    this.toggle.title = this.available ? "" : "当前服务尚未配置 Eureka";
    this.stopButton.disabled = !this.active || this.run.stopping;
    element("compare-history-note").hidden = !this.enabled || !historyLength;
  }

  reset() {
    this.events.replaceChildren();
    this.answer.textContent = "";
    element("eureka-answer-panel").hidden = true;
    setText("eureka-session", "—");
    setText("eureka-elapsed", "—");
    setText("eureka-status", "等待运行对比");
    message("eureka-error", "");
  }

  finish(run, status) {
    if (!run.active) return;
    run.active = false;
    window.clearTimeout(run.stopTimer);
    run.stream?.close();
    setText("eureka-status", status);
    setText("eureka-elapsed", duration(performance.now() - run.started));
    this.notify();
  }

  showEvent(run, event) {
    const data = event.data || {};
    const code = event.type === "progress" ? data.phase || event.type : event.type;
    const label = EUREKA_EVENT_NAMES[code] || code || "事件";
    const name = data.tool_name || data.name || data.subagent_type;
    const status = event.status || data.status;
    const elapsed = performance.now() - run.started;
    const row = node("li", "eureka-event");
    const top = node("div", "event-heading");
    top.append(node("span", "event-name", name ? label + " · " + name : label),
      node("span", "event-time", "+" + duration(Math.max(0, elapsed))));
    const details = node("details");
    const toolTime = typeof data.elapsed_ms === "number" ? duration(data.elapsed_ms) : "";
    const caption = [code, status, toolTime, data.tool_call_id].filter(Boolean).join(" · ");
    details.append(node("summary", "", caption || "事件 JSON"));
    details.addEventListener("toggle", () => {
      if (details.open && details.childElementCount === 1) {
        details.append(node("pre", "", JSON.stringify(event, null, 2)));
      }
    });
    row.append(top, details);
    this.events.append(row);
    setText("eureka-elapsed", duration(performance.now() - run.started));
  }

  receive(run, messageEvent) {
    if (!run.active) return;
    let event;
    try {
      event = JSON.parse(messageEvent.data);
    } catch {
      return;
    }
    const type = event?.type;
    if (!type || type === "heartbeat" || type === "self_message") return;
    const key = messageEvent.lastEventId || event.stream_id || event.event_id || messageEvent.data;
    if (run.seen.has(key)) return;
    run.seen.add(key);
    const data = event.data || {};
    if (type === "answer_chunk" || type === "final_answer" || type === "answer_complete") {
      const chunk = data.chunk || data.answer || data.text;
      if (typeof chunk === "string" && chunk) {
        this.answer.textContent = type === "answer_chunk" ? this.answer.textContent + chunk : chunk;
        element("eureka-answer-panel").hidden = false;
      }
      if (type === "answer_chunk") return;
    }
    this.showEvent(run, event);
    if (type === "completion") {
      this.finish(run, "执行完成");
    } else if (type === "waiting_for_input") {
      this.finish(run, run.stopping || data.reason === "interrupted_by_user" ? "已停止" : "等待输入");
    } else if (type === "interruption_requested") {
      this.finish(run, "已请求停止");
    } else if (type === "error") {
      const detail = data.error_message || data.message || data.error;
      if (typeof detail === "string" && detail) message("eureka-error", detail);
      this.finish(run, "执行失败");
    }
  }

  async start(query) {
    this.reset();
    const run = {active: true, stopping: false, started: performance.now(), seen: new Set()};
    this.run = run;
    setText("eureka-status", "正在创建会话");
    this.notify();
    try {
      const {run_id: token, session_id: session} = await request("/api/eureka/runs", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({query}),
      });
      run.path = "/api/eureka/runs/" + token;
      setText("eureka-session", session);
      setText("eureka-status", run.stopping ? "正在请求停止" : "正在连接 SSE");
      run.stream = new EventSource(run.path + "/events");
      run.stream.onopen = () => {
        if (!run.stopping) setText("eureka-status", "正在接收事件");
      };
      run.stream.onmessage = (event) => this.receive(run, event);
      run.stream.onerror = () => {
        if (run.active && !run.stopping) {
          setText("eureka-status", run.stream.readyState === EventSource.CLOSED
            ? "SSE 连接已关闭"
            : "SSE 连接断开，等待重连");
        }
      };
      if (run.stopping) await this.sendStop(run);
    } catch (error) {
      message("eureka-error", error.message || "创建 Eureka 会话失败。");
      this.finish(run, "创建会话失败");
    }
  }

  stop() {
    const run = this.run;
    if (!this.active || run.stopping) return;
    run.stopping = true;
    message("eureka-error", "");
    setText("eureka-status", run.path ? "正在请求停止" : "会话创建后将立即请求停止");
    this.notify();
    if (run.path) this.sendStop(run);
  }

  async sendStop(run) {
    try {
      const result = await request(run.path + "/stop", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
      });
      if (!run.active) return;
      this.showEvent(run, {type: "stop_ack", data: result});
      if (result.local_cancelled || result.status === "interrupted") {
        this.finish(run, "已停止");
      } else {
        setText("eureka-status", "已请求停止，等待 Agent 确认");
        run.stopTimer = window.setTimeout(() => {
          if (!run.active) return;
          run.stopping = false;
          setText("eureka-status", "停止请求已发送，等待确认");
          this.notify();
        }, 12_000);
      }
    } catch (error) {
      if (!run.active) return;
      const terminalStates = {
        completed: "执行已完成", waiting_for_input: "等待输入", failed: "执行失败", timeout: "执行超时",
      };
      if (Object.hasOwn(terminalStates, error.currentStatus)) {
        this.finish(run, terminalStates[error.currentStatus]);
        return;
      }
      run.stopping = false;
      setText("eureka-status", "停止请求失败");
      message("eureka-error", error.message || "停止失败，请重试。");
      this.notify();
    }
  }
}
