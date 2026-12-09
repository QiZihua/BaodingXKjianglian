/* 前端展示用的版本号（唯一来源）。
 *
 * 为什么单独立一个文件：以前「教师端 4.0」是硬编码在三处界面里的，
 * 每次发版都会漏改，界面上就出现"包装的是 4.1.8、窗口写 4.0"这种尴尬。
 * 现在所有界面都读这里；真正权威的版本仍以内核 /health 的 api_version 为准，
 * 这里只作内核没连上时的兜底显示。
 */
export const APP_VERSION = "5.3.10";

/** 完整的版本短语，如「教师端 4.1.8」 */
export function appLabel(prefix: string): string {
  return `${prefix} ${APP_VERSION}`;
}
