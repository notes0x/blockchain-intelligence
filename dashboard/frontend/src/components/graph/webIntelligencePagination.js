export const INITIAL_WEB_MENTION_COUNT = 10;
const WEB_MENTION_PAGE_SIZE = 5;
export const MAX_WEB_MENTION_COUNT = 20;

export function getNextWebMentionCount(currentCount, totalCount) {
  return Math.min(
    currentCount + WEB_MENTION_PAGE_SIZE,
    totalCount,
    MAX_WEB_MENTION_COUNT,
  );
}
