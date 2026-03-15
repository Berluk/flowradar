import { createI18n } from 'vue-i18n'
import { en } from './en'
import { pl } from './pl'

export type Locale = 'en' | 'pl'

const savedLocale = (localStorage.getItem('locale') as Locale) ?? 'en'

export const i18n = createI18n({
  legacy: false,
  locale: savedLocale,
  fallbackLocale: 'en',
  messages: { en, pl },
})

export function setLocale(locale: Locale) {
  i18n.global.locale.value = locale
  localStorage.setItem('locale', locale)
  document.documentElement.lang = locale
}

