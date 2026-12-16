<script setup lang="ts">
defineProps<{ type: 'trx' | 'usdt' | 'telegram'; size?: number }>()
</script>

<template>
  <svg :width="size || 26" :height="size || 26" viewBox="0 0 32 32" aria-hidden="true">
    <template v-if="type === 'trx'">
      <circle cx="16" cy="16" r="16" fill="#f4404c"/>
      <path d="M6.6 6.5 22 9.2l4 4.1L15 26.5 6.6 6.5 17 15.1 22 9.2M17 15.1l9-1.8M17 15.1l-2 11.4" stroke="white" stroke-width="1.45" fill="none" stroke-linejoin="round"/>
    </template>
    <template v-else-if="type === 'usdt'">
      <circle cx="16" cy="16" r="16" fill="#20b58d"/>
      <path fill="white" d="M7.7 7.6h16.6v3.8H18v3c4.9.2 8.6 1.3 8.6 2.6 0 1.4-3.7 2.5-8.6 2.7v5.4h-4v-5.4c-4.9-.2-8.6-1.3-8.6-2.7 0-1.3 3.7-2.4 8.6-2.6v-3H7.7zM14 15c-4.3.2-7.6 1-7.6 1.8 0 1.1 4.3 1.9 9.6 1.9s9.6-.8 9.6-1.9c0-.8-3.3-1.6-7.6-1.8v2.6h-4z" fill-rule="evenodd"/>
    </template>
    <template v-else>
      <circle cx="16" cy="16" r="16" fill="#29a9eb"/>
      <path d="M6 14.9 24.1 8c1-.3 1.6.2 1.2 1.8l-3.2 13.6c-.2 1.1-1 1.2-1.9.6l-6-4.5c-.8-.6-.9-1.1-.2-1.8l7.3-6.7c.4-.4 0-.6-.5-.3l-10.2 6.5-4.5-1.4c-.9-.3-.9-.6-.1-.9Z" fill="white"/>
    </template>
  </svg>
</template>
