const JobsDesk = {
  props: ['items'],
  template: `
    <div class="rc-card"><h2>浇注工单</h2>
      <table class="rc-table"><thead><tr><th>工单号</th><th>模具</th><th>配方</th><th>状态</th><th>身份</th><th>抬头备注</th></tr></thead>
      <tbody><tr v-for="j in items" :key="j.id">
        <td>{{ j.job_code }}</td><td>{{ j.mold_code }}</td><td>{{ j.recipe_code }}</td>
        <td>{{ j.status }}</td>
        <td><span v-if="j.is_trial_identity" class="rc-tag-trial">试铸·黄绳</span><span v-else>量产</span></td>
        <td>{{ j.note }}</td>
      </tr></tbody></table>
      <p class="rc-hint" v-if="items.some(j => j.is_trial_identity)">
        试铸备注还在工单抬头时，合格待出须空置；不得把试铸计入量产合格。
      </p>
    </div>`
};
