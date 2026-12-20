# Local and shared acquisition materials

Open **Manage Materials** from the experiment planning menu. The table shows
shared and local database records, their revisions and status. New projects have
no built-in reference materials. Project
snapshots remain in the Plan workflow.
**Add** and **Edit** open the existing calibration editor, including
its Bank 1/Bank 2 measurements, fitting controls and plots. **Save Material** in
that editor saves locally and works offline without publishing credentials. The calibration editor has no Delete Material action;
delete records from the Material Manager.

Each material ID appears once. Identical local and shared copies show one shared row.
A personal modification appears in that row with its local-change or conflict status.
**Compare / resolve** shows the shared original. **Delete** on a Local row removes
only the personal copy and restores its shared row if one exists. **Delete** on a
Shared row requests confirmation and administrator authorisation, then removes
that selected record from GitHub. Saved project snapshots are retained. The
planning dropdown disambiguates different IDs with the same name using an ID
suffix. Conflicts are also marked in the manager.

## Storage and projects

Personal records remain in `%LOCALAPPDATA%/SimSetup/acquisition_materials.json`.
Shared records use `shared_materials.json`, and repository settings use
`material_repository.json`. No token is stored in these files.

Version 1/2 name-keyed files migrate on explicit local save to version 3 with
stable IDs. They are not rewritten at startup. Legacy IDs are derived from
names consistently; newly created records receive UUIDs. Renaming an existing
record keeps its ID. Unsupported schema versions or malformed profiles are
reported without overwriting their files.

Projects save the selected profile snapshots, IDs, revisions and display names.
Opening a project overlays its records in memory without changing either
persistent library. Saving an unrelated material cannot persist project snapshots
into the personal file. A shared update pins all currently active profiles so
old planning results keep their original inputs. Choose the material or revision in the Plan tab when changing a project.
A newer database revision of the same material appears as a separate choice,
for example `Alloy [Shared r2]`, while the loaded snapshot remains selected.
Changing the Plan material clears generated predictions through the existing
Plan controls. Save the project again to retain that selection.
The Material Manager changes the database without changing the material selected
for the current project. Use the Plan material selector for project changes.

## Repository setup

A dedicated material repository has not yet been selected. No destination is
configured by default and development has not created or published a live
material database. Configure `owner/name` and an existing branch under
**Repository settings**. The SimSet application repository is rejected as a
publishing destination. Public repositories support anonymous downloads.
Private-repository downloads are not supported by this first implementation.

The shared cache is scoped to the configured repository and branch. Switching
asks to clear the old shared cache, while preserving personal and project data.
Local modifications retain their original base SHA and cannot silently overwrite
a record from a different repository. Copying a previously shared material into
an empty different repository requires an explicit new material identity.

Each shared record is stored as `materials/<uuid>.json`, containing record schema
version 1, ID, integer revision, publication timestamp and the full existing
acquisition profile (schema version 2). One Contents API write publishes one
selected record; unrelated materials are untouched. The first publication can
create the `materials` directory. **Update database** pins the branch to one
commit before listing and reading files to avoid mixed revisions. Malformed
profiles abort the update and preserve the old cache. A listing with 1,000 entries
is rejected rather than partly downloaded.

## Authorisation and publishing

The owner generates the agreed shared GitHub personal access token, restricted
to the dedicated material repository with the contents permissions needed for
publishing and deleting material files. Trusted scientists enter this same token
in SimSet. GitHub enforces
repository permissions and branch rules. Publication is attributed to the token
owner, without reliable attribution to individual administrators.

1. Edit and save a material locally, then select its local row.
2. Choose **Publish**. On first use enter the masked **Publishing token**.
3. Optionally choose **Remember on this computer**.
4. Review the selected material and destination confirmation and publish.

Remembered credentials use Windows Credential Manager through keyring's Windows
backend. Storage is scoped to the Windows user and repository. Another Windows
login or computer needs the token again. There is no plaintext fallback.
If the backend is unavailable, turn off Remember to use session-only
authorisation. **Forget saved token** clears both session and stored credentials.
Expired/revoked tokens require replacement. Error messages point to this recovery
action. Ordinary local editing and anonymous downloads do not need a token.

Tokens never appear in project archives, material JSON, settings or exported
numeric files. HTTP redirects are blocked. Request headers and arbitrary HTTP
exception content are not displayed or logged.

Before publication, the remote record is compared with the saved base SHA. The
update includes GitHub's expected SHA, so concurrent edits cannot overwrite each
other silently. A conflict does not trigger an automatic write retry. Choose
**Update database**, then select the local record and **Compare / resolve**.
The comparison shows both complete versions. **Keep local changes on this
shared base** explicitly updates the local base to the displayed shared version.
Publishing must be requested again and will still detect another concurrent
change. **Delete** on a Local row reverts to the cached approved record instead.

## Verification boundaries

Tests use mocked GitHub transport and a mock credential backend. They cover
migration, record validation, SHA conflicts, permissions failures, network
failures, separate libraries, project round trips, token prompts and reuse,
cancellation and masked errors. No real material repository was created, no live
material was published, and no real token was used. The actual repository/token
permissions and Windows Credential Manager persistence require a controlled
administrator acceptance test. Linux supports local operations and session-only
publishing; remembered credentials intentionally have no Linux storage fallback.




## Shared deletion and historical projects

Deleting a Shared row uses the same administrator token and credential store as
publishing. SimSet confirms the material and destination before authentication.
The API refetches the remote record, checks its expected SHA and issues a DELETE
with that SHA. A stale record, concurrent edit, rejected authorisation or network
failure leaves the local cache and project inputs intact. A successful deletion
removes the shared cache entry and any identical local mirror, while preserving
modified personal copies and all saved/current project snapshots. Other users
receive the removal through Update database. An absent materials folder on an
existing repository/branch is an empty library, including after deleting its last file.

Built-in reference entries are removed from the manager, editor and new Plan
selections. Historical numerical law code remains solely to reopen old projects
that recorded only a reference material name. A loaded legacy project restores
only that project's selected law. Subsequent saves embed its numerical values,
so later changes to application constants do not change the saved project. If a
new calibrated database material shares that name, the legacy law is offered as
`Name [Legacy reference]`. No built-in entries are added to new projects.
# Material descriptions

The Calibration Settings section records slit position, chopper frequency and both
jaw sizes once for all measurements. Signed slit positions are supported; chopper
frequency remains non-negative. These optional records do not affect fitting.
New settings are stored in the profile's `calibration_settings` object, using the
historical `slit_distance_mm` key for compatibility. Local, shared and project
records all retain these settings.

Older profiles with identical settings on every measurement populate the shared
fields automatically. If old measurements differ, the field shows `Mixed legacy
values`: saving it unchanged preserves each measurement's original value. Its
individual values remain visible in run-label tooltips. Replacing or clearing that
field explicitly applies a single value, or no value, to all measurements. New rows
have no legacy value while a mixed field remains unchanged. The measurement table
now has six columns and a single row of measurement, fit, save and close controls.

The calibration editor includes optional material information: alloy or grade,
manufacturing, heat treatment, creator and creation date, editor, last edited date,
and notes. These fields travel with local materials, shared revisions and project
snapshots. Saving fills an absent creation date and updates the last edited date;
names are entered by the scientist. Existing materials without this information
continue to load normally. Descriptions do not affect calibration calculations.

The measurement table labels fitting uncertainty in microstrain. Legacy uncertainty
metrics, exposure units and supplied bank attenuation values are preserved internally
when editing existing profiles; their input fields are hidden from the editor.

