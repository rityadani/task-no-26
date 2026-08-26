import ReactECharts from 'echarts-for-react'
import { motion } from 'framer-motion'
import { Activity, ArrowUpRight, CheckCircle2, ShieldCheck, Workflow, Zap } from 'lucide-react'
import './App.css'

const bhivWebsiteUrl = 'https://www.blackholeinfiverse.com/about'

const kpis = [
  { label: 'Decisions handled', value: '118.4K', delta: '+14.6%', tone: 'emerald' },
  { label: 'Review rate', value: '3.7%', delta: '-0.8%', tone: 'blue' },
  { label: 'Governance score', value: '99.2%', delta: '+0.5%', tone: 'violet' },
  { label: 'Latency p95', value: '142ms', delta: '-18ms', tone: 'amber' },
]

const trendData = [
  { day: 'Mon', approve: 220, review: 80, deny: 30 },
  { day: 'Tue', approve: 260, review: 72, deny: 25 },
  { day: 'Wed', approve: 290, review: 90, deny: 34 },
  { day: 'Thu', approve: 300, review: 98, deny: 38 },
  { day: 'Fri', approve: 340, review: 88, deny: 36 },
  { day: 'Sat', approve: 310, review: 75, deny: 28 },
  { day: 'Sun', approve: 360, review: 92, deny: 31 },
]

const channelMix = [
  { value: 42, name: 'Channel Ops' },
  { value: 31, name: 'Digital KYC' },
  { value: 19, name: 'Compliance' },
  { value: 8, name: 'Workflow' },
]

const policyStatus = [
  { name: 'Approved', value: 18, color: '#34d399' },
  { name: 'Review', value: 6, color: '#60a5fa' },
  { name: 'Pending', value: 2, color: '#fbbf24' },
  { name: 'Blocked', value: 1, color: '#f87171' },
]

const rulePacks = [
  { id: 'default.core', version: '1.0.0', status: 'Governed', decisions: '82.1K', health: 'Healthy' },
  { id: 'risk.underwrite', version: '2.4.1', status: 'Active', decisions: '21.6K', health: 'Healthy' },
  { id: 'compliance.screening', version: '3.1.0', status: 'Validated', decisions: '9.7K', health: 'Healthy' },
  { id: 'custom.test_pack', version: '1.0.0', status: 'Sandbox', decisions: '1.2K', health: 'Monitor' },
]

const lineOptions = {
  backgroundColor: 'transparent',
  tooltip: { trigger: 'axis' },
  legend: {
    bottom: 0,
    textStyle: { color: '#cbd5e1' },
  },
  xAxis: {
    type: 'category',
    data: trendData.map((day) => day.day),
    axisLine: { lineStyle: { color: '#334155' } },
    axisLabel: { color: '#94a3b8' },
  },
  yAxis: {
    type: 'value',
    axisLine: { lineStyle: { color: '#334155' } },
    axisLabel: { color: '#94a3b8' },
    splitLine: { lineStyle: { color: '#1e293b' } },
  },
  grid: { left: 14, right: 14, top: 16, bottom: 36, containLabel: true },
  series: [
    {
      name: 'APPROVE',
      type: 'line',
      smooth: true,
      data: trendData.map((day) => day.approve),
      lineStyle: { width: 3 },
      itemStyle: { color: '#34d399' },
      areaStyle: { color: 'rgba(52, 211, 153, 0.18)' },
    },
    {
      name: 'REVIEW',
      type: 'line',
      smooth: true,
      data: trendData.map((day) => day.review),
      lineStyle: { width: 3 },
      itemStyle: { color: '#60a5fa' },
      areaStyle: { color: 'rgba(96, 165, 250, 0.12)' },
    },
    {
      name: 'DENY',
      type: 'line',
      smooth: true,
      data: trendData.map((day) => day.deny),
      lineStyle: { width: 3 },
      itemStyle: { color: '#f87171' },
      areaStyle: { color: 'rgba(248, 113, 113, 0.12)' },
    },
  ],
}

const donutOptions = {
  backgroundColor: 'transparent',
  tooltip: { trigger: 'item' },
  legend: {
    left: 'center',
    bottom: 0,
    textStyle: { color: '#cbd5e1' },
  },
  series: [
    {
      type: 'pie',
      radius: ['40%', '70%'],
      center: ['50%', '42%'],
      avoidLabelOverlap: false,
      label: { show: false },
      data: channelMix.map((item) => ({ value: item.value, name: item.name })),
      color: ['#34d399', '#60a5fa', '#fbbf24', '#a78bfa'],
    },
  ],
}

const policyOptions = {
  backgroundColor: 'transparent',
  tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
  xAxis: {
    type: 'category',
    data: policyStatus.map((item) => item.name),
    axisLabel: { color: '#94a3b8' },
    axisLine: { lineStyle: { color: '#334155' } },
  },
  yAxis: {
    type: 'value',
    splitLine: { lineStyle: { color: '#1e293b' } },
    axisLabel: { color: '#94a3b8' },
  },
  series: [
    {
      type: 'bar',
      barWidth: 20,
      data: policyStatus.map((item) => ({ value: item.value, itemStyle: { color: item.color } })),
      radius: [8, 8, 0, 0],
    },
  ],
}

function App() {
  return (
    <div className="dashboard-shell">
      <header className="topbar">
        <div>
          <p className="eyebrow">BHIV TANTRA</p>
          <h1>Decision Intelligence Executive Dashboard</h1>
        </div>
        <div className="topbar-badges">
          <span className="status-pill live">Live</span>
          <span className="status-pill">Authority: DECISION_INTELLIGENCE_CORE</span>
        </div>
      </header>

      <section className="kpi-grid">
        {kpis.map((item, index) => (
          <motion.article
            key={item.label}
            className="kpi-card"
            initial={{ opacity: 0, y: 18 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: index * 0.05 }}
          >
            <div className="kpi-meta">
              <span>{item.label}</span>
              <span className={`delta delta-${item.tone}`}>{item.delta}</span>
            </div>
            <div className="kpi-value">{item.value}</div>
          </motion.article>
        ))}
      </section>

      <main className="content-grid">
        <section className="panel panel-wide">
          <div className="panel-header">
            <div>
              <p className="eyebrow secondary">Outcome trend</p>
              <h2>Decision flow over the last 7 days</h2>
            </div>
            <button type="button" className="panel-action">
              <ArrowUpRight size={16} />
              Export
            </button>
          </div>
          <ReactECharts option={lineOptions} style={{ height: 290 }} />
        </section>

        <aside className="panel">
          <div className="panel-header compact">
            <div>
              <p className="eyebrow secondary">Operational health</p>
              <h2>Policy posture</h2>
            </div>
          </div>
          <ReactECharts option={policyOptions} style={{ height: 220 }} />
        </aside>

        <section className="panel">
          <div className="panel-header compact">
            <div>
              <p className="eyebrow secondary">Traffic mix</p>
              <h2>Decision channels</h2>
            </div>
          </div>
          <ReactECharts option={donutOptions} style={{ height: 210 }} />
        </section>

        <section className="panel panel-wide">
          <div className="panel-header compact">
            <div>
              <p className="eyebrow secondary">Governance</p>
              <h2>Rule pack matrix</h2>
            </div>
          </div>

          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Pack</th>
                  <th>Version</th>
                  <th>Status</th>
                  <th>Decisions</th>
                  <th>Health</th>
                </tr>
              </thead>
              <tbody>
                {rulePacks.map((rulePack) => (
                  <tr key={`${rulePack.id}-${rulePack.version}`}>
                    <td>{rulePack.id}</td>
                    <td>{rulePack.version}</td>
                    <td>
                      <span className="table-status status-good">{rulePack.status}</span>
                    </td>
                    <td>{rulePack.decisions}</td>
                    <td>{rulePack.health}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </main>

      <section className="footer-grid">
        <div className="panel metric-callout">
          <div className="icon-wrap emerald"><ShieldCheck size={18} /></div>
          <div>
            <p className="eyebrow secondary">Governance</p>
            <h3>99.2% policy adherence</h3>
          </div>
        </div>
        <div className="panel metric-callout">
          <div className="icon-wrap blue"><Workflow size={18} /></div>
          <div>
            <p className="eyebrow secondary">Replay</p>
            <h3>3.4K traces published</h3>
          </div>
        </div>
        <div className="panel metric-callout">
          <div className="icon-wrap amber"><Zap size={18} /></div>
          <div>
            <p className="eyebrow secondary">Telemetry</p>
            <h3>56 alerts auto-resolved</h3>
          </div>
        </div>
        <a
          className="panel metric-callout bhiv-link-card"
          href={bhivWebsiteUrl}
          target="_blank"
          rel="noreferrer"
          aria-label="Open the BHIV public website"
        >
          <div className="icon-wrap violet"><Activity size={18} /></div>
          <div>
            <p className="eyebrow secondary">BHIV public site</p>
            <h3>Visit blackholeinfiverse.com/about</h3>
          </div>
        </a>
      </section>

      <div className="bottom-strip">
        <CheckCircle2 size={16} />
        <span>Production-grade governance guardrails + deterministic evaluation path are active.</span>
      </div>
    </div>
  )
}

export default App
