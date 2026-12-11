# Deployment: renaming logic_leave_attendance -> otm_leave_attendance (production-safe)

This renames only the module's technical name/folder. All model names (`logic.leave.request`,
`logic.leave.type`, `logic.branch`, etc.) and all `hr.employee` field names
(`logic_branch_id`, `logic_joining_date`, etc.) are **unchanged** — so every existing
database table and column keeps its current name. No data is moved, converted, or
at risk. What changes is only: the addon folder name, the manifest's asset paths,
internal `module.xmlid` references, JS action-tag strings, and the `otm_payroll_bridge`
dependency that points at this module.

Because Odoo tracks an installed module by its technical (folder) name, simply
swapping the folder on disk makes Odoo treat the old name as "missing from disk"
and the new name as "a brand-new, not-installed module" — which would try to
recreate everything from scratch and orphan your existing records' `ir.model.data`
entries. The one-time SQL step below is what tells Odoo "this is the same module,
just renamed," before the new folder is ever loaded.

**Replace `<CONF>`, `<DB>`, and `<SERVICE>` below with this server's actual values**
(for example, on Logic School's production server these are the `lg19` conf file,
the `lgdb_19` database, and the `lg19` service — confirm the exact names for
whichever server you're deploying this on before running anything).

## Step 1 — Backup first (non-negotiable for a module-rename operation)
```bash
pg_dump -Fc <DB> -f /root/backups/<DB>_pre_rename_$(date +%Y%m%d_%H%M).dump
```

## Step 2 — Stop the Odoo service
```bash
sudo systemctl stop <SERVICE>
```

## Step 3 — Run the one-time module-rename SQL
```bash
sudo -u postgres psql -d <DB> <<'SQL'
BEGIN;

UPDATE ir_module_module
SET name = 'otm_leave_attendance'
WHERE name = 'logic_leave_attendance';

UPDATE ir_model_data
SET module = 'otm_leave_attendance'
WHERE module = 'logic_leave_attendance';

UPDATE ir_module_module_dependency
SET name = 'otm_leave_attendance'
WHERE name = 'logic_leave_attendance';

COMMIT;
SQL
```
Confirm it worked before moving on:
```bash
sudo -u postgres psql -d <DB> -c "SELECT name, state FROM ir_module_module WHERE name IN ('logic_leave_attendance','otm_leave_attendance');"
```
You should see exactly one row: `otm_leave_attendance | installed`.

## Step 4 — Swap the addon folders
On the server's custom-addons path:
```bash
# remove the old folder entirely (its DB rows are already migrated above)
sudo rm -rf /path/to/custom-addons/logic_leave_attendance

# place the new otm_leave_attendance folder (from this delivered zip) there
sudo cp -r otm_leave_attendance /path/to/custom-addons/

# also update otm_payroll_bridge in the same pass, since its manifest now
# depends on 'otm_leave_attendance' instead of 'logic_leave_attendance'
sudo rm -rf /path/to/custom-addons/otm_payroll_bridge
sudo cp -r otm_payroll_bridge /path/to/custom-addons/

sudo chown -R <odoo-user>:<odoo-user> /path/to/custom-addons/otm_leave_attendance /path/to/custom-addons/otm_payroll_bridge
```

## Step 5 — Start the service and run the CLI upgrade
```bash
sudo systemctl start <SERVICE>
# give it a few seconds to come up, then:
sudo -u <odoo-user> /path/to/odoo-bin -c <CONF> -d <DB> \
  -u otm_leave_attendance,otm_payroll_bridge --stop-after-init
```
This refreshes views/menus/assets cleanly under the new names. Do this via CLI,
never the UI Upgrade button, for any Python-file change — a running process can
otherwise keep the old module's code in memory.

## Step 6 — Restart normally and verify
```bash
sudo systemctl restart <SERVICE>
```
Then check, as a user:
1. Settings > Apps > search "Leave & Attendance" — shows installed once, under the new name, no duplicate entry.
2. Open the Overview Dashboard, Attendance Dashboard, Leave Balance screens — they load with existing data (same employees, same leave balances, same attendance history — nothing should look different).
3. Submit and approve one test leave request end-to-end, and confirm it still syncs to payroll via `otm_payroll_bridge` (check the new `hr.leave` record gets created as before).
4. `grep` the Odoo log for any `logic_leave_attendance` string during this startup — there should be none; if there is, something on this server references the old name and was missed.

## Rollback (if anything looks wrong before Step 4's `rm -rf`)
Steps 1-3 are safely reversible up until you delete the old folder in Step 4:
```sql
BEGIN;
UPDATE ir_module_module SET name = 'logic_leave_attendance' WHERE name = 'otm_leave_attendance';
UPDATE ir_model_data SET module = 'logic_leave_attendance' WHERE module = 'otm_leave_attendance';
UPDATE ir_module_module_dependency SET name = 'logic_leave_attendance' WHERE name = 'otm_leave_attendance';
COMMIT;
```
Once Step 4 has deleted the old folder, rollback means restoring the Step 1 backup instead.
