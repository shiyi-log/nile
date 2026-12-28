// @vitest-environment node
import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, test } from 'vitest'

test('TypeScript 同时检查 Vue 脚本和模板', () => {
  // 只在独立的临时项目中注入错误，避免干扰开发服务器和正常构建。
  const dir = mkdtempSync(join(import.meta.dirname, 'typecheck-'))
  try {
    writeFileSync(join(dir, 'tsconfig.json'), JSON.stringify({
      extends: '../../tsconfig.json',
      include: ['Probe.vue'],
    }))
    writeFileSync(join(dir, 'Probe.vue'), `<script setup lang="ts">
const count: number = 'wrong'
</script>
<template>{{ count.missing }}</template>`)
    const check = spawnSync('tsc', [
      '--project', dir, '--runExternalCode', '--noEmit', '--pretty', 'false',
    ], { encoding: 'utf8', timeout: 20000 })
    if (check.error) throw check.error
    expect(check.status).not.toBe(0)
    expect(check.stdout).toMatch(/Probe\.vue\(2,\d+\): error TS2322/)
    expect(check.stdout).toMatch(/Probe\.vue\(4,\d+\): error TS2339/)
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
}, 25000)
