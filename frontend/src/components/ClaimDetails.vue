<script setup lang="ts">
import { ArrowUpRight } from 'lucide-vue-next'
import type { FaucetGroup, Result } from '../api'

defineProps<{ result: Result; group?: FaucetGroup }>()
</script>

<template>
  <div v-for="(line, index) in result.lines" :key="index">{{ line }}</div>
  <a v-if="result.status === 'restricted'" class="link" href="https://t.me/SpamBot" target="_blank" rel="noreferrer">
    查看限制详情<ArrowUpRight :size="14"/>
  </a>
  <a v-else-if="group && (result.status === 'username_required' || result.status === 'group_muted')"
    class="link" :href="group.url" target="_blank" rel="noreferrer">
    打开目标群组<ArrowUpRight :size="14"/>
  </a>
</template>

<style scoped>
.link { width: fit-content; margin-top: 5px; }
</style>
