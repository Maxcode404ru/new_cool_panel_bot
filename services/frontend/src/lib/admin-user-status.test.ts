import assert from "node:assert/strict";
import test from "node:test";
import { execFileSync } from "node:child_process";

const rendered = JSON.parse(execFileSync(process.execPath, [
  "--experimental-strip-types",
  "--input-type=module",
  "-e",
  `
    import { createElement } from "react";
    import ReactDOMServer from "react-dom/server";
    import {
      AdminBotBlockedBadge,
      AdminUserStatusIndicator,
      getAdminUserStatus,
    } from "./src/components/cabinet/admin/users/user-status-indicators.ts";

    const labels = { active: "Active", banned: "Banned", traitor: "Blocked the bot" };
    const baseUser = { is_banned: false, telegram_id: null, bot_blocked: false };
    const render = (element) => ReactDOMServer.renderToStaticMarkup(element);
    const listBadge = (user) => render(createElement(AdminBotBlockedBadge, {
      user: { ...baseUser, ...user },
      badge: createElement("span", { className: "bot-blocked-badge" }, labels.traitor),
    }));
    const detailStatus = (user) => render(createElement(AdminUserStatusIndicator, {
      user: { ...baseUser, ...user },
      labels,
    }));
    const staleUnlinked = { telegram_id: null, bot_blocked: true };
    const linkedBlocked = { telegram_id: 123456, bot_blocked: true };
    const linkedUnblocked = { telegram_id: 123456, bot_blocked: false };
    const banned = { is_banned: true, telegram_id: 123456, bot_blocked: true };

    console.log(JSON.stringify({
      statuses: {
        staleUnlinked: getAdminUserStatus({ ...baseUser, ...staleUnlinked }),
        linkedBlocked: getAdminUserStatus({ ...baseUser, ...linkedBlocked }),
        linkedUnblocked: getAdminUserStatus({ ...baseUser, ...linkedUnblocked }),
        banned: getAdminUserStatus({ ...baseUser, ...banned }),
      },
      listBadges: {
        staleUnlinked: listBadge(staleUnlinked),
        linkedBlocked: listBadge(linkedBlocked),
        linkedUnblocked: listBadge(linkedUnblocked),
        banned: listBadge(banned),
      },
      detailStatuses: {
        staleUnlinked: detailStatus(staleUnlinked),
        linkedBlocked: detailStatus(linkedBlocked),
        linkedUnblocked: detailStatus(linkedUnblocked),
        banned: detailStatus(banned),
      },
    }));
  `,
], { encoding: "utf8" }));

test("admin user list hides stale bot-blocked flags without a Telegram ID", () => {
  assert.equal(rendered.statuses.staleUnlinked, "active");
  assert.equal(rendered.listBadges.staleUnlinked, "");
  assert.match(rendered.detailStatuses.staleUnlinked, />Active<\/div>$/);
});

test("admin user list renders the bot-blocked badge only for linked blocked users", () => {
  assert.equal(rendered.statuses.linkedBlocked, "traitor");
  assert.match(rendered.listBadges.linkedBlocked, /class="bot-blocked-badge">Blocked the bot/);
  assert.equal(rendered.statuses.linkedUnblocked, "active");
  assert.equal(rendered.listBadges.linkedUnblocked, "");
});

test("admin user detail status follows Telegram linkage and keeps banned precedence", () => {
  assert.equal(rendered.statuses.banned, "banned");
  assert.match(rendered.detailStatuses.linkedBlocked, />Blocked the bot<\/div>$/);
  assert.match(rendered.detailStatuses.linkedBlocked, /text-amber-500/);
  assert.match(rendered.detailStatuses.linkedUnblocked, />Active<\/div>$/);
  assert.match(rendered.detailStatuses.banned, />Banned<\/div>$/);
  assert.match(rendered.detailStatuses.banned, /text-accent-bright/);
  assert.equal(rendered.listBadges.banned, "");
});
