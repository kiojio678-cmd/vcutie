"""Isolated trial/demo + permanent-membership registry for BBC and Album lifetime chats.

Safety invariants:
* No member is removed unless they joined via an invite created for a trial here.
* Existing/paid/protected members are never removed by the trial expiry worker.
* Unknown API membership must never be interpreted as absent or removable.
* Telegram Bot API cannot enumerate arbitrary hidden channel members; scan KNOWN IDs.
* Permanent membership is mirrored into an independent Turso table; subscription
  and Railway pairing ownership metadata are not modified.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

LOG = logging.getLogger(__name__)
UTC = timezone.utc


def now():
    return datetime.now(UTC).isoformat()


def _date(s):
    try:
        value = datetime.fromisoformat(str(s))
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    except (TypeError, ValueError):
        return None


def membership_state(value):
    raw = getattr(value, "status", "")
    s = str(getattr(raw, "value", raw)).lower()
    if s in {"member", "administrator", "creator", "owner"}:
        return "member"
    if s == "restricted":
        return "member" if getattr(value, "is_member", False) else "absent"
    if s in {"left", "kicked", "banned"}:
        return "absent"
    return "unknown"


class LifetimeDemoProtection:
    def __init__(self, connect, cloud, chats, *, demo_minutes=7, invite_minutes=10):
        self.connect = connect
        self.cloud = cloud
        self.chats = {str(k): int(v) for k,v in chats.items() if int(v) < 0}
        self.chat_to_product = {v:k for k,v in self.chats.items()}
        if len(self.chat_to_product) != len(self.chats):
            raise ValueError("Lifetime BBC and Album chats must be distinct")
        self.demo_minutes = max(1, min(30, int(demo_minutes)))
        self.invite_minutes = max(2, min(30, int(invite_minutes)))
        self._lock = asyncio.Lock()
        self._scan_lock = asyncio.Lock()
        self._mirror_lock = asyncio.Lock()
        self.last_issue = ''
        self.strict_access_check = None
        self.scan_count = 0

    def initialize(self):
        c = self.connect()
        try:
            c.execute('''CREATE TABLE IF NOT EXISTS lifetime_permanent_members (
                chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
                first_seen_at TEXT NOT NULL, last_verified_at TEXT NOT NULL,
                source TEXT NOT NULL, cloud_synced_at TEXT,
                PRIMARY KEY (chat_id,user_id))''')
            c.execute('''CREATE INDEX IF NOT EXISTS lifetime_perm_mirror_idx
                ON lifetime_permanent_members(cloud_synced_at,first_seen_at)''')
            c.execute('''CREATE TABLE IF NOT EXISTS lifetime_product_demos (
                chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
                state TEXT NOT NULL, invite_link TEXT NOT NULL,
                requested_at TEXT NOT NULL, invite_expires_at TEXT NOT NULL,
                joined_at TEXT, ends_at TEXT, finished_at TEXT,
                PRIMARY KEY (chat_id,user_id))''')
            c.execute('''CREATE INDEX IF NOT EXISTS lifetime_demo_due_idx
                ON lifetime_product_demos(state,ends_at)''')
            c.execute('''CREATE TABLE IF NOT EXISTS lifetime_perm_scan (
                chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
                state TEXT NOT NULL, checked_at TEXT NOT NULL,
                PRIMARY KEY(chat_id,user_id))''')
            c.commit()
        finally:
            c.close()

    def is_protected(self, chat_id, uid):
        if self.strict_access_check:
            decision = self.strict_access_check(chat_id, uid)
            if decision is not None:
                # Review means never remove while the eligibility lookup is uncertain.
                return decision in ('paid', 'legacy', 'manual', 'review')
        c = self.connect()
        try:
            if c.execute('''SELECT 1 FROM lifetime_permanent_members
                    WHERE chat_id=? AND user_id=?''', (int(chat_id),int(uid))).fetchone():
                return True
            product = self.chat_to_product.get(int(chat_id))
            if product is None:
                return False
            return bool(c.execute('''SELECT 1 FROM lifetime_entitlements
                   WHERE user_id=? AND product_code=? AND status='active' LIMIT 1''',
                   (int(uid),product)).fetchone())
        finally:
            c.close()

    def protected_by_registry(self, chat_id, uid):
        c = self.connect()
        try:
            return bool(c.execute('SELECT 1 FROM lifetime_permanent_members WHERE chat_id=? AND user_id=?',
                (int(chat_id),int(uid))).fetchone())
        finally:
            c.close()

    def protect(self, chat_id, uid, source):
        chat_id, uid = int(chat_id), int(uid)
        if chat_id not in self.chat_to_product or uid <= 0:
            raise ValueError('Not a configured lifetime chat/user')
        if self.strict_access_check:
            decision = self.strict_access_check(chat_id, uid)
            if decision is not None and decision not in ('paid', 'legacy'):
                # Membership alone (or a temporary manual grant) is NOT a lifetime purchase.
                return False
        stamp=now()
        c=self.connect()
        try:
            c.execute('''INSERT INTO lifetime_permanent_members
               (chat_id,user_id,first_seen_at,last_verified_at,source,cloud_synced_at)
               VALUES (?,?,?,?,?,NULL)
               ON CONFLICT(chat_id,user_id) DO UPDATE SET
                 last_verified_at=excluded.last_verified_at''',
                (chat_id,uid,stamp,stamp,str(source)))
            # Existing access always wins over a pending or active trial; leave
            # completed historical trial rows as history.
            c.execute('''UPDATE lifetime_product_demos SET
                 state='permanent', finished_at=?
                 WHERE chat_id=? AND user_id=? AND state IN ('invited','active')''',
                 (stamp,chat_id,uid))
            c.commit()
        finally:
            c.close()

    def _session(self, chat_id, uid):
        c=self.connect()
        try:
            return c.execute('''SELECT state,invite_link,invite_expires_at,joined_at,ends_at
               FROM lifetime_product_demos WHERE chat_id=? AND user_id=?''',
               (int(chat_id),int(uid))).fetchone()
        finally:
            c.close()

    async def request(self, bot, uid, product):
        """(status, detail). A Telegram membership failure never starts a trial."""
        uid=int(uid)
        chat_id=self.chats.get(str(product))
        if not chat_id or uid <= 0:
            return 'error', 'Invalid BBC/Album configuration'
        async with self._lock:
            if self.strict_access_check and self.strict_access_check(chat_id,uid)=='review':
                return 'error', 'Access verification is pending. Contact Admin if needed.'
            if self.is_protected(chat_id,uid):
                return 'permanent', '♾️ तुमचा Lifetime/जुना सदस्य access आधीच सुरक्षित आहे. Demoची गरज नाही.'
            try:
                member = await bot.get_chat_member(chat_id=chat_id, user_id=uid)
                state=membership_state(member)
            except Exception as exc:
                LOG.warning('Lifetime demo membership precheck failed chat=%s uid=%s err=%s',chat_id,uid,type(exc).__name__)
                return 'error', '⚠️ Channel सदस्यत्व तपासता आले नाही. Botला Admin permission आहे का तपासा.'
            if state=='unknown':
                return 'error', '⚠️ सदस्यत्वाची खात्री करता आली नाही. थोड्या वेळाने पुन्हा प्रयत्न करा.'
            row=self._session(chat_id,uid)
            if state=='member':
                # A trial visitor may click Demo again before the Telegram join
                # update/poll reaches us. This MUST NOT grandfather their trial.
                if row and row[0]=='approved':
                    ends=self._active(chat_id,uid)
                    if ends:
                        try:
                            await bot.revoke_chat_invite_link(chat_id=chat_id, invite_link=row[1])
                        except Exception:
                            pass
                        await self._announce(bot, uid, str(product), ends)
                        return 'active', '⏱ तुमचा Demo सुरू झाला. समाप्ती: '+str(ends)
                    return 'error', '⚠️ Demo join पडताळता आला नाही. Adminशी संपर्क साधा.'
                if row and row[0]=='invited':
                    # Joining with some OTHER invite must never turn someone
                    # into an expiring demo guest.
                    return 'pending', '⏳ तुमची Demo join request तपासली जात आहे.'
                if row and row[0]=='active':
                    return 'active', '⏱ Demo सुरू आहे. समाप्ती: '+str(row[4] or '')
                if row and row[0]=='completed':
                    return 'used', '🎁 या Lifetime Groupचा Demo पूर्ण झाला आहे.'
                if self.protect(chat_id,uid,'already_in_lifetime_channel') is False:
                    return 'error', 'Existing membership needs an Admin access check.'
                return 'permanent', '♾️ तुम्ही आधीपासून या Lifetime Groupमध्ये आहात. तुमची permanent entry सुरक्षित केली आहे.'
            if row:
                status, link, expires, joined, ends=row
                if status=='active':
                    return 'active', '⏱ Demo सुरू आहे. समाप्ती: '+str(ends or '')
                if status=='approved':
                    return 'pending', '⏳ तुमची Demo request approve झाली आहे. Join पूर्ण झाल्यावर 7 मिनिटे सुरू होतील.'
                if status=='invited' and (_date(expires) or datetime.min.replace(tzinfo=UTC))>datetime.now(UTC):
                    return 'invite', str(link)
                if status in ('completed','permanent'):
                    return 'used', '🎁 या Lifetime Groupचा Demo तुम्ही आधीच वापरला आहे.'
                # An *invited* trial that was never joined can be regenerated.
                if status=='invited' and link:
                    try:
                        await bot.revoke_chat_invite_link(chat_id=chat_id, invite_link=link)
                    except Exception:
                        pass
            current=datetime.now(UTC)
            expire=current+timedelta(minutes=self.invite_minutes)
            try:
                invite=await bot.create_chat_invite_link(
                    chat_id=chat_id,
                    name=f'demo_{product}_{str(uid)[-8:]}_{int(current.timestamp()) % 1000000}',
                    creates_join_request=True,
                    expire_date=expire,
                )
            except Exception as exc:
                LOG.warning('Lifetime demo invite creation failed: %s',type(exc).__name__)
                return 'error', '❌ Demo Link तयार करता आली नाही. Botला Invite Users permission द्या.'
            link=str(invite.invite_link)
            c=self.connect()
            try:
                c.execute('''INSERT INTO lifetime_product_demos
                  (chat_id,user_id,state,invite_link,requested_at,invite_expires_at,joined_at,ends_at,finished_at)
                  VALUES (?,?,'invited',?,?,?,NULL,NULL,NULL)
                  ON CONFLICT(chat_id,user_id) DO UPDATE SET
                    state='invited',invite_link=excluded.invite_link,
                    requested_at=excluded.requested_at,
                    invite_expires_at=excluded.invite_expires_at,
                    joined_at=NULL,ends_at=NULL,finished_at=NULL''',
                  (chat_id,uid,link,current.isoformat(),expire.isoformat()))
                c.commit()
            except Exception:
                try:
                    await bot.revoke_chat_invite_link(chat_id=chat_id,invite_link=link)
                except Exception:
                    pass
                raise
            finally:
                c.close()
            return 'invite',link

    def _active(self, chat_id, uid):
        c=self.connect()
        try:
            stamp=now()
            ends=(datetime.now(UTC)+timedelta(minutes=self.demo_minutes)).isoformat()
            cur=c.execute('''UPDATE lifetime_product_demos SET state='active',joined_at=?,ends_at=?
                 WHERE chat_id=? AND user_id=? AND state='approved' ''',
                 (stamp,ends,int(chat_id),int(uid)))
            c.commit()
            return ends if cur.rowcount else None
        finally:
            c.close()

    async def _announce(self, bot, uid, product, ends):
        try:
            await bot.send_message(
                chat_id=int(uid), text=(f'🎁 {product.upper()} Lifetime Group Demo सुरू झाला!\n'
                    f'⏱ {self.demo_minutes} मिनिटे. वेळ: {ends}\n'
                    'Demo संपल्यावर फक्त Demoने आलेल्या सदस्याचा access संपेल; '
                    'आधीच्या Lifetime सदस्यांना काढले जाणार नाही.'))
        except Exception as exc:
            LOG.debug('Lifetime trial notification unavailable uid=%s reason=%s',uid,type(exc).__name__)

    def _pending_by_link(self, chat_id, link):
        if not link:
            return None
        c = self.connect()
        try:
            return c.execute("""SELECT user_id,state,invite_expires_at
                FROM lifetime_product_demos WHERE chat_id=? AND invite_link=?""",
                (int(chat_id), str(link))).fetchone()
        finally:
            c.close()

    async def handle_join_request(self, bot, req, *, accepting=True):
        """Approve only the exact owner of a Bot-created trial request link.

        Returns 'unhandled' for non-trial requests so the original paid
        entitlement join-request handler can run without modification.
        """
        chat_id = int(getattr(getattr(req, 'chat', None), 'id', 0) or 0)
        uid = int(getattr(getattr(req, 'from_user', None), 'id', 0) or 0)
        link = str(getattr(getattr(req, 'invite_link', None), 'invite_link', '') or '')
        if chat_id not in self.chat_to_product or uid <= 0:
            return 'unhandled'
        row = self._pending_by_link(chat_id, link)
        if not row:
            return 'unhandled'
        owner, status, expires = int(row[0]), str(row[1]), row[2]
        valid = (accepting and uid == owner and status == 'invited'
                 and (_date(expires) or datetime.min.replace(tzinfo=UTC)) > datetime.now(UTC)
                 and not self.is_protected(chat_id, uid))
        if valid:
            try:
                member = await bot.get_chat_member(chat_id=chat_id, user_id=uid)
                valid = membership_state(member) == 'absent'
            except Exception:
                valid = False  # A Telegram precheck failure MUST NOT approve access.
        if not valid:
            try:
                await bot.decline_chat_join_request(chat_id=chat_id, user_id=uid)
            except Exception as exc:
                LOG.warning('Demo join request decline failed: %s', type(exc).__name__)
            # A forwarded private demo URL becomes unsafe. Revoke and let the
            # rightful owner request a freshly bound single-use URL.
            if owner != uid or not accepting:
                await self._retire_link(bot, chat_id, owner, link)
            return 'rejected'
        # Pre-mark before Telegram approval; a chat_member event can arrive
        # before approve_chat_join_request returns.
        c = self.connect()
        try:
            cur = c.execute("""UPDATE lifetime_product_demos SET state='approved'
                WHERE chat_id=? AND user_id=? AND invite_link=? AND state='invited'""",
                (chat_id, uid, link))
            c.commit()
            if not cur.rowcount:
                return 'rejected'
        finally:
            c.close()
        try:
            await bot.approve_chat_join_request(chat_id=chat_id, user_id=uid)
        except Exception as exc:
            LOG.warning('Demo join request approval failed: %s', type(exc).__name__)
            c = self.connect()
            try:
                c.execute("""UPDATE lifetime_product_demos SET state='invited'
                    WHERE chat_id=? AND user_id=? AND invite_link=? AND state='approved'""",
                    (chat_id, uid, link))
                c.commit()
            finally:
                c.close()
            return 'error'
        # Fallback for missing chat_member updates: get_chat_member + poll job.
        try:
            member = await bot.get_chat_member(chat_id=chat_id, user_id=uid)
            if membership_state(member) == 'member':
                ends = self._active(chat_id, uid)
                if ends:
                    try:
                        await bot.revoke_chat_invite_link(chat_id=chat_id, invite_link=link)
                    except Exception:
                        pass
                    await self._announce(bot, uid, self.chat_to_product[chat_id], ends)
        except Exception:
            pass
        return 'approved'

    async def _retire_link(self, bot, chat_id, uid, link):
        try:
            await bot.revoke_chat_invite_link(chat_id=chat_id, invite_link=link)
        except Exception:
            pass
        c = self.connect()
        try:
            c.execute("""UPDATE lifetime_product_demos
                SET state='unused_expired', finished_at=?
                WHERE chat_id=? AND user_id=? AND invite_link=? AND state='invited'""",
                (now(), int(chat_id), int(uid), str(link)))
            c.commit()
        finally:
            c.close()

    async def cancel_pending(self, bot, product):
        chat_id = self.chats.get(str(product))
        if not chat_id:
            return 0
        c = self.connect()
        try:
            rows = c.execute("""SELECT user_id,invite_link FROM lifetime_product_demos
                WHERE chat_id=? AND state='invited'""", (int(chat_id),)).fetchall()
        finally:
            c.close()
        for uid, link in rows:
            await self._retire_link(bot, chat_id, uid, link)
        return len(rows)

    def status_for(self, uid, product):
        chat_id = self.chats.get(str(product))
        if not chat_id:
            return 'unavailable'
        if self.is_protected(chat_id, uid):
            return 'lifetime'
        row = self._session(chat_id, uid)
        if not row:
            return 'available'
        state = str(row[0])
        if state in {'completed','permanent'}:
            return 'used' if state == 'completed' else 'lifetime'
        if state == 'active':
            return 'active until ' + str(row[4] or '')
        if state == 'approved':
            return 'joining'
        if state == 'invited':
            if (_date(row[2]) or datetime.min.replace(tzinfo=UTC)) > datetime.now(UTC):
                return 'invite pending'
            return 'available'
        return 'available'

    async def reset_used(self, bot, uid, product):
        """Admin-only manual reset; never reset a current member/active trial."""
        chat_id = self.chats.get(str(product))
        if not chat_id or self.is_protected(chat_id, uid):
            return False, 'Lifetime / permanent user protected'
        try:
            member = await bot.get_chat_member(chat_id=chat_id, user_id=int(uid))
            if membership_state(member) != 'absent':
                return False, 'Group membership uncertain or active; reset blocked'
        except Exception:
            return False, 'Telegram membership check failed; reset blocked'
        row = self._session(chat_id, uid)
        if row and row[0] in {'approved', 'active'}:
            return False, 'Active or approved trial; reset blocked'
        if row and row[0] == 'invited':
            await self._retire_link(bot, chat_id, uid, row[1])
        c = self.connect()
        try:
            c.execute("DELETE FROM lifetime_product_demos WHERE chat_id=? AND user_id=?",
                      (int(chat_id), int(uid)))
            c.commit()
        finally:
            c.close()
        return True, 'Demo reset for selected product'

    async def observe_join(self, bot, cm):
        """Only a join approved for an enrolled demo can start a trial."""
        chat_id = int(getattr(getattr(cm, 'chat', None), 'id', 0) or 0)
        if chat_id not in self.chat_to_product:
            return
        old = membership_state(cm.old_chat_member)
        new = membership_state(cm.new_chat_member)
        if new != 'member' or old == 'member':
            return
        uid = int(getattr(cm.new_chat_member.user, 'id', 0) or 0)
        if not uid:
            return
        used_link = str(getattr(getattr(cm, 'invite_link', None), 'invite_link', '') or '')
        owner_row = self._pending_by_link(chat_id, used_link) if used_link else None
        if owner_row and int(owner_row[0]) != uid:
            # Someone joined through a link bound to someone else. Never
            # classify them as a paid / permanent member or as an expiring demo.
            LOG.warning('Forwarded Lifetime demo link used by another account: chat=%s', chat_id)
            return
        existing = self._session(chat_id, uid)
        if self.is_protected(chat_id, uid):
            self.protect(chat_id, uid, 'member_join_existing_access')
            return
        if existing and existing[0] == 'approved':
            if used_link and used_link != str(existing[1]):
                self.protect(chat_id, uid, 'independent_non_demo_join')
                return
            ends = self._active(chat_id, uid)
            if ends:
                try:
                    await bot.revoke_chat_invite_link(chat_id=chat_id, invite_link=existing[1])
                except Exception:
                    pass
                await self._announce(bot, uid, self.chat_to_product[chat_id], ends)
            return
        if existing and existing[0] == 'invited':
            # Do not count a join from another link as a trial. If Telegram
            # does not include the link, leave pending and fail closed.
            if used_link and used_link != str(existing[1]):
                self.protect(chat_id, uid, 'independent_non_demo_join')
            return
        # A non-demo join must NOT automatically become a Lifetime purchase.
        # Historical paid members are protected by entitlement/known-member
        # verification, and cleanup never touches untracked arrivals.

    async def poll_unobserved(self, bot, *, limit=15):
        """Catch trial joins when the chat_member event was not delivered."""
        c=self.connect()
        try:
            rows=c.execute('''SELECT chat_id,user_id,invite_link,invite_expires_at
                FROM lifetime_product_demos WHERE state IN ('invited','approved')
                ORDER BY requested_at LIMIT ?''',(int(limit),)).fetchall()
        finally:
            c.close()
        count=0
        for chat_id,uid,link,invite_exp in rows:
            if self.is_protected(chat_id,uid):
                self.protect(chat_id,uid,'access_during_pending_trial')
                continue
            try:
                mem=await bot.get_chat_member(chat_id=chat_id,user_id=uid)
                state=membership_state(mem)
            except Exception as exc:
                self.last_issue=f'Pending demo poll: {type(exc).__name__}'
                continue
            current_session = self._session(chat_id, uid)
            if state=='member' and current_session and str(current_session[0]) == 'approved':
                # Only a Bot-APPROVED request starts a timed demo. A member who
                # joined independently must never be scheduled for removal.
                ends=self._active(chat_id,uid)
                if ends:
                    try:
                        await bot.revoke_chat_invite_link(chat_id=chat_id,invite_link=link)
                    except Exception:
                        pass
                    await self._announce(bot,uid,self.chat_to_product[chat_id],ends)
                    count+=1
            elif state=='absent':
                if (_date(invite_exp) or datetime.min.replace(tzinfo=UTC)) < datetime.now(UTC):
                    c=self.connect()
                    try:
                        c.execute('''UPDATE lifetime_product_demos SET state='unused_expired',finished_at=?
                           WHERE chat_id=? AND user_id=? AND state IN ('invited','approved') ''',
                           (now(),int(chat_id),int(uid)))
                        c.commit()
                    finally:
                        c.close()
            await asyncio.sleep(0.04)
        return count

    async def remove_due_demos(self, bot, *, limit=20):
        """Only delete time-limited demo arrivals; fail closed on uncertainty."""
        c=self.connect()
        try:
            rows=c.execute('''SELECT chat_id,user_id,invite_link
                  FROM lifetime_product_demos WHERE state='active' AND ends_at<=?
                  ORDER BY ends_at LIMIT ?''',(now(),int(limit))).fetchall()
        finally:
            c.close()
        results={'completed':0,'protected':0,'retry':0, 'finished': []}
        for chat_id,uid,link in rows:
            if self.is_protected(chat_id,uid):
                self.protect(chat_id,uid,'lifetime_access_protection')
                results['protected']+=1
                continue
            try:
                member=await bot.get_chat_member(chat_id=chat_id,user_id=uid)
                state=membership_state(member)
            except Exception as exc:
                LOG.warning('Lifetime demo cleanup verification failed uid=%s (%s)',uid,type(exc).__name__)
                results['retry']+=1
                continue
            if state=='unknown':
                results['retry']+=1
                continue
            if state=='member':
                raw=getattr(member,'status','')
                role=str(getattr(raw,'value',raw)).lower()
                if role in {'creator','administrator','owner'}:
                    self.protect(chat_id,uid,'member_is_channel_admin')
                    results['protected']+=1
                    continue
                # A last-moment transaction re-check, to avoid racing a payment.
                if self.is_protected(chat_id,uid):
                    self.protect(chat_id,uid,'paid_during_demo')
                    results['protected']+=1
                    continue
                try:
                    await bot.ban_chat_member(chat_id=chat_id,user_id=uid)
                    await bot.unban_chat_member(chat_id=chat_id,user_id=uid,only_if_banned=True)
                except Exception as exc:
                    LOG.warning('Lifetime temporary demo cleanup failed uid=%s (%s)',uid,type(exc).__name__)
                    results['retry']+=1
                    continue
            c=self.connect()
            try:
                c.execute('''UPDATE lifetime_product_demos SET state='completed',finished_at=?
                     WHERE chat_id=? AND user_id=? AND state='active' ''',(now(),int(chat_id),int(uid)))
                c.commit()
            finally:
                c.close()
            results['completed']+=1
            results['finished'].append((int(uid), self.chat_to_product[int(chat_id)]))
        return results

    def _known_users(self):
        return '''SELECT user_id FROM users WHERE user_id>0
            UNION SELECT user_id FROM lifetime_entitlements WHERE user_id>0
            UNION SELECT user_id FROM group_members WHERE user_id>0'''

    def choose_scan(self, chat_id, *, limit=25, min_age_h=24):
        cutoff=(datetime.now(UTC)-timedelta(hours=int(min_age_h))).isoformat()
        c=self.connect()
        try:
            rows=c.execute(f'''SELECT x.user_id FROM ({self._known_users()}) x
                LEFT JOIN lifetime_perm_scan p ON p.chat_id=? AND p.user_id=x.user_id
                WHERE p.checked_at IS NULL OR p.checked_at<?
                ORDER BY CASE WHEN p.checked_at IS NULL THEN 0 ELSE 1 END,
                  p.checked_at ASC, x.user_id ASC LIMIT ?''',
                (int(chat_id),cutoff,int(limit))).fetchall()
            return [int(x[0]) for x in rows]
        finally:
            c.close()

    def _scan_record(self, chat_id, uid, status):
        c=self.connect()
        try:
            c.execute('''INSERT INTO lifetime_perm_scan(chat_id,user_id,state,checked_at)
                  VALUES (?,?,?,?) ON CONFLICT(chat_id,user_id) DO UPDATE SET
                     state=excluded.state,checked_at=excluded.checked_at''',
                (int(chat_id),int(uid),str(status),now()))
            c.commit()
        finally:
            c.close()

    async def scan_known(self, bot, *, limit=25, night=False):
        if self._scan_lock.locked():
            return 0
        async with self._scan_lock:
            n=0
            for product,chat_id in self.chats.items():
                try:
                    self_member=await bot.get_chat_member(chat_id=chat_id,user_id=bot.id)
                    role=str(getattr(getattr(self_member,'status',''),'value',getattr(self_member,'status',''))).lower()
                    if role not in {'administrator','creator','owner'}:
                        self.last_issue=f'{product}: bot must be channel Admin to scan'
                        continue
                except Exception as exc:
                    self.last_issue=f'{product}: admin verification failed ({type(exc).__name__})'
                    continue
                for uid in self.choose_scan(chat_id,limit=limit,min_age_h=(48 if night else 24)):
                    try:
                        mem=await bot.get_chat_member(chat_id=chat_id,user_id=uid)
                        state=membership_state(mem)
                        self._scan_record(chat_id,uid,state)
                        n+=1
                        if state=='member':
                            # Trial visitors NEVER become permanent through a scan.
                            if self._session(chat_id,uid) is None or self.is_protected(chat_id,uid):
                                self.protect(chat_id,uid,'grandfathered_member_scan')
                    except Exception as exc:
                        self.last_issue=f'{product} scan: {type(exc).__name__}'
                        self._scan_record(chat_id,uid,'unknown')
                    await asyncio.sleep(0.08)
            self.scan_count+=n
            return n

    def _dirty_protection(self,limit=50):
        c=self.connect()
        try:
            return c.execute('''SELECT chat_id,user_id,first_seen_at,source FROM lifetime_permanent_members
                WHERE cloud_synced_at IS NULL ORDER BY first_seen_at LIMIT ?''',(int(limit),)).fetchall()
        finally:
            c.close()

    async def mirror(self):
        if not self.cloud or self._mirror_lock.locked():
            return 0
        async with self._mirror_lock:
            rows=self._dirty_protection()
            if not rows:
                return 0
            def _save():
                self.cloud.atomic([('''CREATE TABLE IF NOT EXISTS lifetime_permanent_members_v1 (
                    chat_id INTEGER NOT NULL,user_id INTEGER NOT NULL,first_seen_at TEXT NOT NULL,
                    source TEXT NOT NULL,PRIMARY KEY(chat_id,user_id))''',())])
                self.cloud.atomic([('''INSERT OR IGNORE INTO lifetime_permanent_members_v1
                   (chat_id,user_id,first_seen_at,source) VALUES (?,?,?,?)''',tuple(row)) for row in rows])
                c=self.connect()
                try:
                    for chat_id,uid,first_seen,source in rows:
                        c.execute('''UPDATE lifetime_permanent_members SET cloud_synced_at=?
                          WHERE chat_id=? AND user_id=? AND first_seen_at=?''',
                          (now(),int(chat_id),int(uid),str(first_seen)))
                    c.commit()
                finally:
                    c.close()
            try:
                await asyncio.to_thread(_save)
                return len(rows)
            except Exception as exc:
                self.last_issue=f'Lifetime Turso mirror: {type(exc).__name__}'
                LOG.warning('%s',self.last_issue)
                return 0

    def stats(self):
        c=self.connect()
        try:
            ret={}
            for product,chat_id in self.chats.items():
                protected=int(c.execute('''SELECT count(*) FROM lifetime_permanent_members
                    WHERE chat_id=?''',(int(chat_id),)).fetchone()[0])
                entitlements=int(c.execute('''SELECT count(*) FROM lifetime_entitlements
                    WHERE product_code=? AND status='active' ''',(product,)).fetchone()[0])
                sessions=dict((str(k),int(v)) for k,v in c.execute('''SELECT state,count(*) FROM lifetime_product_demos
                    WHERE chat_id=? GROUP BY state''',(int(chat_id),)).fetchall())
                coverage=int(c.execute('SELECT count(*) FROM lifetime_perm_scan WHERE chat_id=?',(int(chat_id),)).fetchone()[0])
                known=int(c.execute(f'SELECT count(*) FROM ({self._known_users()})').fetchone()[0])
                ret[product]={'chat_id':chat_id,'protected':protected,'paid':entitlements,
                    'sessions':sessions,'known':known,'scanned':coverage}
            return ret
        finally:
            c.close()
