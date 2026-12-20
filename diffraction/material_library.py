"""Personal/shared material records and publishing, independent of Qt."""
from __future__ import annotations
import base64
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import tempfile
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, build_opener, HTTPRedirectHandler
from .acquisition import MaterialAcquisitionProfile

class LibraryError(ValueError):
    pass

class PublishConflict(LibraryError):
    pass

def atomic_json(path: Path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    name = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as handle:
            name = handle.name
            json.dump(payload, handle, indent=2, allow_nan=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
    finally:
        if name and Path(name).exists():
            Path(name).unlink()

def checked_profile(payload, *, publish=False):
    if not isinstance(payload, dict) or payload.get('schema_version', 1) not in (1, 2):
        raise LibraryError('Unsupported material profile schema.')
    try:
        json.dumps(payload, allow_nan=False)
        profile = MaterialAcquisitionProfile.from_dict(payload)
        for number in (profile.mu_per_mm, profile.log_scale, profile.rms_log_residual):
            if number is not None and not math.isfinite(number):
                raise ValueError('Fit coefficients must be finite.')
        if not profile.name or profile.exposure_unit != 'uAmp' or not profile.uncertainty_metric:
            raise ValueError('A name, uncertainty metric and uAmp exposure unit are required.')
        if publish and (profile.requires_bank_assignment or not profile.available_banks):
            raise ValueError('Assign banks and refit this legacy material before publishing.')
        if len({p.bank_scope for p in profile.bank_profiles}) != len(profile.bank_profiles):
            raise ValueError('Duplicate bank calibration.')
        if profile.bank_scope not in ('Bank 1', 'Bank 2', 'Both banks independently', 'Combined fit'):
            raise ValueError('Invalid bank scope.')
        for child in payload.get('bank_profiles', []):
            checked_profile(child, publish=publish)
        for bank in profile.available_banks:
            curve = profile.for_bank(bank)
            if curve.bank_profiles or not curve.observations:
                raise ValueError('Invalid bank calibration structure.')
            if any(o.bank != bank for o in curve.observations):
                raise ValueError('Observation bank does not match its calibration.')
            if curve.mu_per_mm is not None and curve.mu_per_mm < 0:
                raise ValueError('Effective mu must be non-negative.')
            if curve.rms_log_residual is not None and curve.rms_log_residual < 0:
                raise ValueError('Fit residual must be non-negative.')
            curve.required_uamp(curve.observations[0].path_length_mm, 1, 1)
    except (ValueError, KeyError, TypeError, OverflowError) as exc:
        raise LibraryError('Invalid material profile: ' + str(exc)) from None
    return profile

@dataclass(frozen=True)
class MaterialRecord:
    id: str
    revision: int
    profile: MaterialAcquisitionProfile
    published_at: str = ''
    base_sha: str = ''

    @classmethod
    def local(cls, profile):
        # Deterministic identifiers migrate existing name-keyed libraries.
        return cls(str(uuid.uuid5(uuid.NAMESPACE_URL, 'simset/material/' + profile.name.casefold())), 0, profile)

    def to_dict(self):
        return dict(schema_version=1, id=self.id, revision=self.revision,
                    profile=self.profile.to_dict(), published_at=self.published_at, base_sha=self.base_sha)

    @classmethod
    def from_dict(cls, payload, *, publish=False):
        if not isinstance(payload, dict) or payload.get('schema_version') != 1:
            raise LibraryError('Unsupported material record schema.')
        try:
            identifier = str(uuid.UUID(payload['id']))
            revision = payload['revision']
            if type(revision) is not int or revision < 0:
                raise ValueError('Invalid material revision.')
            return cls(identifier, revision, checked_profile(payload['profile'], publish=publish),
                       str(payload.get('published_at', '')), str(payload.get('base_sha', '')))
        except (KeyError, TypeError, ValueError) as exc:
            raise LibraryError('Invalid material record: ' + str(exc)) from None

def material_record_key(record):
    return (record.id, record.revision, json.dumps(record.profile.to_dict(), sort_keys=True))


class MaterialLibrary:
    def __init__(self, personal_path):
        self.path = Path(personal_path)
        self.cache_path = self.path.with_name('shared_materials.json')
        self.config_path = self.path.with_name('material_repository.json')
        self.personal = self._read(self.path, legacy=True)
        self.shared = self._read(self.cache_path)
        if self.cache_path.exists():
            scope = json.loads(self.cache_path.read_text(encoding='utf-8')).get('repository_config')
            if scope != self.config():
                self.shared = {}

    @staticmethod
    def _read(path, legacy=False):
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if legacy and (isinstance(data, list) or data.get('version', 1) in (1, 2)):
                records = [MaterialRecord.local(checked_profile(p)) for p in
                           (data if isinstance(data, list) else data.get('profiles', []))]
            else:
                if not isinstance(data, dict) or data.get('version') != 3:
                    raise LibraryError('Unsupported material library version.')
                records = [MaterialRecord.from_dict(p) for p in data['records']]
            if len({r.id for r in records}) != len(records):
                raise LibraryError('Duplicate material identifiers.')
            return {r.id: r for r in records}
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise LibraryError(f'Cannot read {path.name}: {exc}') from None

    def write_personal(self):
        atomic_json(self.path, {'version': 3, 'records': [r.to_dict() for r in self.personal.values()]})

    def save_local(self, profile, origin=None):
        checked_profile(profile.to_dict())
        existing = next((r for r in self.personal.values() if r.profile.name == profile.name), None)
        record = replace(origin or existing, profile=profile) if origin or existing else replace(MaterialRecord.local(profile), id=str(uuid.uuid4()))
        if any(r.id != record.id and r.profile.name.casefold() == profile.name.casefold() for r in self.personal.values()):
            raise LibraryError('A different local material already uses this name.')
        old = self.personal.copy()
        self.personal[record.id] = record
        try:
            self.write_personal()
        except Exception:
            self.personal = old
            raise
        return record

    def discard_local(self, identifier):
        old = self.personal.copy()
        self.personal.pop(identifier, None)
        try:
            self.write_personal()
        except Exception:
            self.personal = old
            raise

    def install_shared(self, records):
        if len({r.id for r in records}) != len(records):
            raise LibraryError('Duplicate shared material identifiers.')
        for r in records:
            checked_profile(r.profile.to_dict(), publish=True)
        atomic_json(self.cache_path, {'version': 3, 'repository_config': self.config(),
                                      'records': [r.to_dict() for r in records]})
        self.shared = {r.id: r for r in records}

    def active(self, project=(), project_names=None):
        records = dict(self.shared)
        records.update(self.personal)
        profiles, origins = {}, {}
        for record in records.values():
            key = record.profile.name
            if key in profiles:
                key += ' [' + record.id[:8] + ']'
            profiles[key] = replace(record.profile, name=key)
            origins[key] = record
        for identifier, shared in self.shared.items():
            local = self.personal.get(identifier)
            if local is not None and material_record_key(local) != material_record_key(shared):
                key = f'{shared.profile.name} [Shared r{shared.revision}]'
                if key in origins and material_record_key(origins[key]) != material_record_key(shared):
                    key += ' [' + shared.id[:8] + ']'
                profiles[key] = replace(shared.profile, name=key)
                origins[key] = shared
        for record in project:
            key = (project_names or {}).get(material_record_key(record),
                        (project_names or {}).get(record.id, record.profile.name))
            current = origins.get(key)
            if current is not None and material_record_key(current) != material_record_key(record):
                kind = 'Local' if current.id in self.personal and self.personal[current.id] == current else 'Shared'
                alternative = f'{current.profile.name} [{kind} r{current.revision}]'
                if alternative in origins and material_record_key(origins[alternative]) != material_record_key(current):
                    alternative += ' [' + current.id[:8] + ']'
                profiles[alternative] = replace(current.profile, name=alternative)
                origins[alternative] = current
            profiles[key] = replace(record.profile, name=key)
            origins[key] = record
        return profiles, origins

    def config(self):
        if not self.config_path.exists():
            return {'repository': '', 'branch': 'main'}
        return RepositoryConfig(**json.loads(self.config_path.read_text(encoding='utf-8'))).to_dict()

@dataclass(frozen=True)
class RepositoryConfig:
    repository: str
    branch: str = 'main'

    def validate(self):
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', self.repository):
            raise LibraryError('Set the dedicated material repository as owner/name.')
        if self.repository.casefold() == 'rayzhang2024/simset':
            raise LibraryError('Choose a dedicated material repository, separate from the application.')
        if not self.branch or any(c in self.branch for c in '\r\n'):
            raise LibraryError('Enter a branch name.')

    def to_dict(self):
        return {'repository': self.repository, 'branch': self.branch}

class CredentialStore:
    """Windows Credential Manager only, with no file-storage fallback."""
    def _backend(self):
        try:
            from keyring.backends.Windows import WinVaultKeyring
            return WinVaultKeyring()
        except Exception:
            raise LibraryError('Windows Credential Manager is unavailable. Install keyring or use a token for this session only.') from None

    def get(self, repository):
        try:
            return self._backend().get_password('SimSet material publishing', repository)
        except LibraryError:
            raise
        except Exception:
            raise LibraryError('Cannot read the saved publishing credential.') from None

    def set(self, repository, token):
        try:
            self._backend().set_password('SimSet material publishing', repository, token)
        except LibraryError:
            raise
        except Exception:
            raise LibraryError('Cannot remember the publishing credential. Use session-only authorisation.') from None

    def delete(self, repository):
        try:
            backend = self._backend()
            if backend.get_password('SimSet material publishing', repository):
                backend.delete_password('SimSet material publishing', repository)
        except LibraryError:
            raise
        except Exception:
            raise LibraryError('Cannot forget the saved publishing credential.') from None

class GitHubMaterials:
    """Selected-profile Contents API writes with expected SHAs and bounded HTTPS reads."""
    def __init__(self, config, transport=None):
        config.validate()
        self.config = config
        class NoRedirect(HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None
        self.transport = transport or build_opener(NoRedirect()).open

    def request(self, path, *, token=None, payload=None, missing=False, ref=None, commit=False, method=None):
        url = 'https://api.github.com/repos/' + self.config.repository + ('/commits/' if commit else '/contents/') + path
        if payload is None and not commit:
            url += '?ref=' + quote(ref or self.config.branch, safe='')
        headers = {'Accept': 'application/vnd.github+json', 'User-Agent': 'SimSet-material-library', 'X-GitHub-Api-Version': '2022-11-28'}
        if token:
            headers['Authorization'] = 'Bearer ' + token
        try:
            request = Request(url, headers=headers, data=None if payload is None else json.dumps(payload).encode(),
                              method=method or ('GET' if payload is None else 'PUT'))
            with self.transport(request, timeout=20) as response:
                if response.geturl().split('/')[2] != 'api.github.com':
                    raise LibraryError('Unexpected publishing response host.')
                data = response.read(8 * 1024 * 1024 + 1)
                if len(data) > 8 * 1024 * 1024:
                    raise LibraryError('Material response is too large.')
                return json.loads(data)
        except HTTPError as exc:
            if exc.code == 404 and missing:
                return None
            if exc.code in (409, 422):
                raise PublishConflict('The remote material changed. Update database, compare the revisions and retry explicitly.') from None
            if exc.code in (401, 403):
                raise LibraryError('GitHub rejected authorisation. Use Forget saved token, then retry the operation to enter a replacement, or check repository permissions and branch rules.') from None
            raise LibraryError(f'GitHub request failed (HTTP {exc.code}). Check the repository and branch.') from None
        except (URLError, TimeoutError, OSError):
            raise LibraryError('GitHub is unavailable or the request timed out. Local edits are preserved.') from None
        except (ValueError, KeyError, TypeError):
            raise LibraryError('GitHub returned invalid material data.') from None

    def get_record(self, identifier, token=None, ref=None):
        data = self.request('materials/' + identifier + '.json', token=token, missing=True, ref=ref)
        if data is None:
            return None
        try:
            if data['encoding'] != 'base64' or not re.fullmatch('[0-9a-f]{40}', data['sha']):
                raise ValueError()
            record = MaterialRecord.from_dict(json.loads(base64.b64decode(data['content'])), publish=True)
            if record.id != identifier:
                raise ValueError()
            return replace(record, base_sha=data['sha'])
        except (ValueError, KeyError, TypeError):
            raise LibraryError('Invalid remote material record.') from None

    def download(self):
        commit = self.request(quote(self.config.branch, safe=''), commit=True)
        if not isinstance(commit, dict) or not re.fullmatch('[0-9a-f]{40}', str(commit.get('sha', ''))):
            raise LibraryError('Invalid shared-library commit.')
        listing = self.request('materials', missing=True, ref=commit['sha'])
        if listing is None:
            # Deleting the final file removes the folder from a Git tree. The
            # repository/branch was validated above, so this is an empty library.
            return []
        if not isinstance(listing, list) or len(listing) >= 1000:
            raise LibraryError('Unsupported shared library listing size.')
        records = []
        for item in listing:
            if not isinstance(item, dict):
                raise LibraryError('Invalid shared library entry.')
            if item.get('type') == 'file' and item.get('name', '').endswith('.json'):
                try:
                    identifier = str(uuid.UUID(item['name'][:-5]))
                except ValueError:
                    raise LibraryError('Shared library contains an invalid material filename.') from None
                record = self.get_record(identifier, ref=commit['sha'])
                if record is None:
                    raise LibraryError('Library changed during download. Update again.')
                records.append(record)
        return records

    def publish(self, local, token):
        checked_profile(local.profile.to_dict(), publish=True)
        remote = self.get_record(local.id, token)
        if (remote is None and local.base_sha) or (remote is not None and remote.base_sha != local.base_sha):
            raise PublishConflict('The remote material differs from the local base. Update database and compare before publishing.')
        revision = (remote.revision if remote else 0) + 1
        record = replace(local, revision=revision, published_at=datetime.now(timezone.utc).isoformat(), base_sha='')
        payload = {'message': f'Publish material {local.profile.name} revision {revision}', 'branch': self.config.branch,
                   'content': base64.b64encode(json.dumps(record.to_dict(), allow_nan=False).encode()).decode()}
        if remote:
            payload['sha'] = remote.base_sha
        data = self.request('materials/' + local.id + '.json', token=token, payload=payload)
        try:
            sha = data['content']['sha']
            if not re.fullmatch('[0-9a-f]{40}', sha):
                raise ValueError()
            return replace(record, base_sha=sha)
        except (KeyError, TypeError, ValueError):
            raise LibraryError('Publication response was incomplete. Update database to verify before retrying.') from None



    def delete(self, record, token):
        remote = self.get_record(record.id, token)
        if remote is None or remote.base_sha != record.base_sha:
            raise PublishConflict('The shared material changed or was already deleted. Update database before deleting.')
        payload = {'message': f'Delete material {remote.profile.name}', 'branch': self.config.branch,
                   'sha': remote.base_sha}
        self.request('materials/' + remote.id + '.json', token=token, payload=payload, method='DELETE')
        return remote
