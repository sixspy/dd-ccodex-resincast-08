const MetricDashboard = {
  props: ['tiles', 'busyBays', 'lowPails', 'trialHeld', 'shadowDrafts'],
  emits: ['open-pour', 'open-claim'],
  template: `
    <section>
      <div class="rc-tiles">
        <div class="rc-tile" v-for="(n, label) in tiles" :key="label">
          <h3>{{ label }}</h3>
          <div class="num">{{ n }}</div>
        </div>
      </div>
      <div v-if="trialHeld" class="rc-card rc-trial-banner">
        <p>试铸件在制 {{ trialHeld }} 件：黄绳耳标仍在，合格待出栏保持空置；试铸不得出厂，不得贴可出标签。</p>
        <p v-if="shadowDrafts">影子量产草案 {{ shadowDrafts }} 份，须经确认不是试铸后才可原子升正。</p>
      </div>
      <div class="rc-actions">
        <button class="rc-btn-primary" @click="$emit('open-pour')">开浇注</button>
        <button class="rc-btn-ghost" @click="$emit('open-claim')">占模具</button>
      </div>
      <div class="rc-card">
        <p>固化房占用：{{ busyBays }} 间 · 低余量料桶：{{ lowPails }} 桶</p>
      </div>
    </section>
  `,
};
