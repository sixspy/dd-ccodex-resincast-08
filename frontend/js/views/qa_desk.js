const QaDesk = {
  props: ['items'],
  template: `
    <div class="rc-card"><h2>硬度样</h2>
      <p class="rc-hint">硬度样合格只说明样条达标，不等于这件可以当量产出库。</p>
      <table class="rc-table"><thead><tr><th>样号</th><th>工单</th><th>结果</th><th>身份</th><th>可出</th></tr></thead>
      <tbody><tr v-for="s in items" :key="s.id">
        <td>{{ s.sample_code }}</td><td>{{ s.job_code }}</td><td>{{ s.result }}</td>
        <td><span v-if="s.is_trial" class="rc-tag-trial">试铸·黄绳</span><span v-else>量产</span></td>
        <td>{{ s.release_ok ? '可出' : (s.release_blocked_reason || '—') }}</td>
      </tr></tbody></table></div>`
};
