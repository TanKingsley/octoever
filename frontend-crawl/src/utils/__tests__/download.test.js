import { describe, it, expect } from 'vitest'
import { filenameFrom } from '../download.js'

/* 下载文件名一律以服务端 Content-Disposition 为准 —— 导出可能是 csv / xlsx / zip
   （正文超长时后端自动改出 zip），前端写死扩展名会把 zip 存成 .csv。读不到该头才用兜底名。 */
function res(cd) {
  return { headers: { get: () => cd } }
}

describe('filenameFrom', () => {
  it('取服务端文件名（zip 的正确带出扩展名）', () => {
    expect(filenameFrom(res('attachment; filename=task_1_t_long.zip'), 'x.csv'))
      .toBe('task_1_t_long.zip')
  })

  it('带引号 / RFC5987 编码的头照样解析', () => {
    expect(filenameFrom(res('attachment; filename="a b.csv"'), 'x')).toBe('a b.csv')
    expect(filenameFrom(res("attachment; filename*=UTF-8''%E4%B8%AD%E6%96%87.csv"), 'x'))
      .toBe('中文.csv')
  })

  it('无该头（如入口链接导出）→ 用调用方给的兜底名', () => {
    expect(filenameFrom(res(''), 'data-source_sds_a_urls.csv'))
      .toBe('data-source_sds_a_urls.csv')
    expect(filenameFrom(res(null), 'task_1.csv')).toBe('task_1.csv')
  })

  it('头不可读（跨域抛错）→ 兜底，不冒泡异常', () => {
    const hostile = { headers: { get: () => { throw new Error('cross-origin') } } }
    expect(filenameFrom(hostile, 'f.csv')).toBe('f.csv')
  })
})
