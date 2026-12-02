/** lunar-javascript 没有自带类型声明，这里只声明我们用到的部分。 */
declare module 'lunar-javascript' {
  interface LunarDate {
    getFestivals(): string[]
    getJieQi(): string
    getDay(): number
    getDayInChinese(): string
    getMonthInChinese(): string
  }

  interface SolarDate {
    getFestivals(): string[]
    getLunar(): LunarDate
  }

  const lunar: {
    Solar: {
      fromYmd(year: number, month: number, day: number): SolarDate
    }
  }

  export default lunar
}
