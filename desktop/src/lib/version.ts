/* 前端展示用的版本号（唯一来源）。
 *
 * ★ 2026-12-11 修复：本文件以前硬编码 "5.7.0"，出包时只升了 package.json /
 *   Cargo.toml / version.py，漏改这里 → 5.8.1 安装包左上角仍显示 5.7.0。
 *   现在直接读构建期注入的 __APP_VERSION__（vite.config.ts 从 package.json 注入），
 *   与 package.json 单一真源绑定，以后发版再也不会漏改。
 *   真正权威的版本仍以内核 /health 的 api_version 为准，这里只是前端兜底显示。
 */
export const APP_VERSION = __APP_VERSION__;

/** 完整的版本短语，如「教师端 4.1.8」 */
export function appLabel(prefix: string): string {
  return `${prefix} ${APP_VERSION}`;
}
