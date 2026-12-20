"""Material manager with local editing and optional remembered-token publishing."""
from dataclasses import replace
import json
from PyQt5.QtCore import QThread
from PyQt5.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLineEdit,
    QCheckBox, QPushButton, QLabel, QTableWidget, QTableWidgetItem, QAbstractItemView,
    QHeaderView, QDialogButtonBox, QMessageBox, QPlainTextEdit)
from .material_library import (RepositoryConfig, GitHubMaterials, CredentialStore,
    LibraryError, PublishConflict, atomic_json)

class AuthorisePublishing(QDialog):
    def __init__(self, name, repository, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Authorise publishing')
        self.resize(580, 250)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f'Publish {name} to {repository}.'))
        layout.addWidget(QLabel('Publishing token'))
        self.token = QLineEdit()
        self.token.setObjectName('publishingToken')
        self.token.setEchoMode(QLineEdit.Password)
        layout.addWidget(self.token)
        self.remember = QCheckBox('Remember on this computer')
        self.remember.setChecked(True)
        layout.addWidget(self.remember)
        layout.addWidget(QLabel('Stored in Windows Credential Manager.'))
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.publish = buttons.addButton('Authorise and publish', QDialogButtonBox.AcceptRole)
        self.publish.setEnabled(False)
        self.token.textChanged.connect(lambda t: self.publish.setEnabled(bool(t.strip())))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

class Job(QThread):
    def __init__(self, operation, parent):
        super().__init__(parent)
        self.operation, self.value, self.error = operation, None, None

    def run(self):
        try:
            self.value = self.operation()
        except PublishConflict as exc:
            self.error = ('conflict', str(exc))
        except LibraryError as exc:
            self.error = ('library', str(exc))
        except Exception:
            self.error = ('unexpected', 'Operation could not complete. Local edits are preserved.')
        finally:
            self.operation = None

class MaterialManager(QDialog):
    def __init__(self, window, *, credentials=None, client_factory=GitHubMaterials):
        super().__init__(window)
        self.window, self.library = window, window.material_library
        self.credentials, self.client_factory = credentials or CredentialStore(), client_factory
        self._task, self.rows = None, []
        if not hasattr(window, '_publishing_tokens'):
            window._publishing_tokens = {}
        self.tokens = window._publishing_tokens
        self.setWindowTitle('SimSet | Material Manager')
        self.resize(880, 520)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel('Edit materials locally and publish approved changes to the shared library.'))
        self.destination = QLabel()
        layout.addWidget(self.destination)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(['Material', 'Library', 'Revision', 'Status'])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self.selection_changed)
        layout.addWidget(self.table, 1)
        self.summary, self.message = QLabel(), QLabel()
        for widget in (self.summary, self.message):
            widget.setWordWrap(True)
            layout.addWidget(widget)
        actions = QHBoxLayout()
        self.buttons = {}
        for label, slot in [('Add', self.add), ('Edit / save locally', self.edit),
                            ('Discard local', self.discard), ('Update library', self.update_library),
                            ('Publish…', self.publish), ('Close', self.reject)]:
            button = QPushButton(label)
            button.clicked.connect(slot)
            actions.addWidget(button)
            self.buttons[label] = button
        layout.addLayout(actions)
        settings = QHBoxLayout()
        for label, slot in [('Repository settings…', self.settings), ('Forget saved token', self.forget),
                            ('Compare / resolve…', self.compare), ('Use selected in project', self.adopt)]:
            button = QPushButton(label)
            button.clicked.connect(slot)
            settings.addWidget(button)
        layout.addLayout(settings)
        self.settings_buttons = [settings.itemAt(i).widget() for i in range(settings.count())]
        self.refresh()

    def config(self):
        return RepositoryConfig(**self.library.config())

    def refresh(self):
        self.rows = [('Built-in', None, name) for name in self.window.material_builtin_names()]
        for kind, records in [('Shared', self.library.shared.values()), ('Local', self.library.personal.values()),
                              ('Project snapshot', self.window.project_material_records)]:
            self.rows += [(kind, r, r.profile.name) for r in records]
        self.table.setRowCount(len(self.rows))
        name_ids = {}
        for _, record, name in self.rows:
            if record:
                name_ids.setdefault(name.casefold(), set()).add(record.id)
        for row, (kind, record, name) in enumerate(self.rows):
            status = 'Available'
            if record:
                remote = self.library.shared.get(record.id)
                if len(name_ids[name.casefold()]) > 1:
                    status = 'Name conflict — different identifiers'
                elif kind == 'Project snapshot':
                    status = 'Pinned to project; use selected to change'
                elif kind == 'Shared':
                    status = 'Cached approved revision'
                elif remote is None:
                    status = 'Local only'
                elif record.profile.to_dict() == remote.profile.to_dict():
                    status = 'Up to date' if record.base_sha == remote.base_sha else 'New shared revision available'
                else:
                    status = 'Local changes' if record.base_sha == remote.base_sha else 'Conflict — compare shared revision'
            for col, text in enumerate([name, kind, str(record.revision) if record else '—', status]):
                self.table.setItem(row, col, QTableWidgetItem(text))
        try:
            config = self.config()
            self.destination.setText('Shared repository: ' + (config.repository or 'Not configured') + ' / ' + config.branch)
        except Exception:
            self.destination.setText('Repository configuration is invalid. Open Repository settings.')
        self.selection_changed()

    def selected(self):
        row = self.table.currentRow()
        return self.rows[row] if 0 <= row < len(self.rows) else (None, None, None)

    def selection_changed(self):
        kind, record, _ = self.selected()
        busy = self._task is not None
        self.buttons['Edit / save locally'].setEnabled(not busy and kind is not None)
        self.buttons['Publish…'].setEnabled(not busy and record is not None and kind != 'Shared')
        self.buttons['Discard local'].setEnabled(not busy and kind == 'Local')
        self.summary.setText('' if record is None else
            f'ID {record.id} · Bank calibrations {record.profile.available_banks} · Published {record.published_at or "not yet"}')

    def add(self):
        index = self.window.count_time_material.currentIndex()
        self.window.count_time_material.setCurrentIndex(-1)
        self.window.open_material_acquisition_calibration_dialog()
        if self.window.count_time_material.currentIndex() < 0:
            self.window.count_time_material.setCurrentIndex(index)
        self.refresh()

    def edit(self):
        kind, record, name = self.selected()
        if kind is None:
            return
        if record is None:
            self.window.count_time_material.setCurrentText(name)
        self.window.open_material_acquisition_calibration_dialog(initial_record=record)
        self.window._refresh_material_profiles()
        self.refresh()

    def discard(self):
        kind, record, _ = self.selected()
        if kind != 'Local' or QMessageBox.question(self, 'Discard local changes',
            'Remove this personal copy? The cached shared revision and project snapshots are retained.') != QMessageBox.Yes:
            return
        try:
            self.library.discard_local(record.id)
            self.window._refresh_material_profiles()
            self.window.refresh_count_time_material_items()
            self.refresh()
        except Exception:
            self.message.setText('Cannot discard the personal copy. Check local file permissions.')

    def settings(self):
        dialog = QDialog(self)
        dialog.setWindowTitle('Material repository settings')
        layout, form = QVBoxLayout(dialog), QFormLayout()
        try:
            config = self.config()
        except Exception:
            config = RepositoryConfig('')
        repository, branch = QLineEdit(config.repository), QLineEdit(config.branch)
        form.addRow('Dedicated repository (owner/name)', repository)
        form.addRow('Branch', branch)
        layout.addLayout(form)
        layout.addWidget(QLabel('Public repositories support token-free downloads. Configure a dedicated repository before publishing.'))
        error = QLabel()
        layout.addWidget(error)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        layout.addWidget(buttons)
        def save():
            try:
                config = RepositoryConfig(repository.text().strip(), branch.text().strip())
                config.validate()
                try:
                    previous = self.config()
                except Exception:
                    previous = None
                changed = config != previous
                if changed and self.library.shared and QMessageBox.question(dialog, 'Change material repository',
                    'Clear the cached shared library for the previous repository/branch? Personal edits and project snapshots will be retained.') != QMessageBox.Yes:
                    return
                atomic_json(self.library.config_path, config.to_dict())
                if changed:
                    self.library.install_shared([])
                    self.window._refresh_material_profiles()
                    self.window.refresh_count_time_material_items()
                dialog.accept()
            except LibraryError as exc:
                error.setText(str(exc))
            except Exception:
                error.setText('Cannot save repository settings.')
        buttons.accepted.connect(save)
        buttons.rejected.connect(dialog.reject)
        dialog.exec_()
        self.refresh()

    def forget(self):
        try:
            config = self.config()
            self.tokens.pop(config.repository, None)
            self.credentials.delete(config.repository)
            self.message.setText('Publishing token forgotten.')
        except LibraryError as exc:
            self.message.setText(str(exc))

    def run_job(self, operation, callback):
        self.message.setText('Working…')
        task = self._task = Job(operation, self)
        for widget in [*self.buttons.values(), *self.settings_buttons, self.table]:
            widget.setEnabled(False)
        def finished():
            self._task = None
            for widget in [*self.buttons.values(), *self.settings_buttons, self.table]:
                widget.setEnabled(True)
            if task.error:
                self.message.setText(task.error[1])
            else:
                try:
                    callback(task.value)
                except LibraryError as exc:
                    self.message.setText(str(exc))
                except Exception:
                    self.message.setText('Operation completed remotely but could not be saved locally. Update library to verify.')
            task.value = None
            task.deleteLater()
            self.refresh()
        task.finished.connect(finished)
        task.start()

    def update_library(self):
        try:
            client = self.client_factory(self.config())
        except LibraryError as exc:
            self.message.setText(str(exc))
            return
        current_records = dict(self.window.material_origins)
        def install(records):
            self.library.install_shared(records)
            self.window.project_material_records = list({r.id: r for r in current_records.values()}.values())
            self.window.project_material_names = {record.id: name for name, record in current_records.items()}
            self.window._refresh_material_profiles()
            self.window.refresh_count_time_material_items()
            self.message.setText('Shared library updated. Local edits and the current project selection are retained. Use selected in project to adopt a revision.')
        self.run_job(client.download, install)

    def publish(self):
        kind, record, name = self.selected()
        if record is None or kind == 'Shared':
            return
        try:
            config = self.config()
            client = self.client_factory(config)
            token = self.tokens.get(config.repository)
            if not token:
                try:
                    token = self.credentials.get(config.repository)
                except LibraryError:
                    token = None
            remember = False
            if not token:
                dialog = AuthorisePublishing(name, config.repository, self)
                if dialog.exec_() != QDialog.Accepted:
                    dialog.token.clear()
                    return
                token, remember = dialog.token.text().strip(), dialog.remember.isChecked()
                dialog.token.clear()
            remote = self.library.shared.get(record.id)
            summary = 'New shared material' if remote is None else f'Update revision {record.revision} → {remote.revision + 1}'
            if QMessageBox.question(self, 'Publish selected material',
                f'{summary}\n{name}\nDestination: {config.repository} / {config.branch}\n'
                'Only this material will be published. Continue?') != QMessageBox.Yes:
                return
        except LibraryError as exc:
            self.message.setText(str(exc))
            return
        def published(result):
            self.tokens[config.repository] = token
            message = 'Published successfully.'
            if remember:
                try:
                    self.credentials.set(config.repository, token)
                except LibraryError as exc:
                    message += ' ' + str(exc)
            records = dict(self.library.shared)
            records[result.id] = result
            self.library.install_shared(list(records.values()))
            if result.id in self.library.personal:
                self.library.save_local(result.profile, result)
            self.window._refresh_material_profiles()
            self.window.refresh_count_time_material_items()
            self.message.setText(message)
        self.run_job(lambda: client.publish(record, token), published)

    def compare(self):
        kind, record, _ = self.selected()
        remote = None if record is None else self.library.shared.get(record.id)
        if record is None or remote is None:
            self.message.setText('Update library and select a local/project material with the same shared identifier.')
            return
        dialog = QDialog(self)
        dialog.setWindowTitle('Compare shared revision')
        dialog.resize(700, 500)
        layout, text = QVBoxLayout(dialog), QPlainTextEdit()
        text.setReadOnly(True)
        text.setPlainText(json.dumps({'local_or_project': record.to_dict(), 'shared': remote.to_dict()}, indent=2))
        layout.addWidget(text)
        keep, cancel = QPushButton('Keep local changes on this shared base'), QPushButton('Cancel')
        layout.addWidget(QLabel('This explicitly authorises publishing your local changes over the displayed shared revision.'))
        layout.addWidget(keep)
        layout.addWidget(cancel)
        keep.clicked.connect(dialog.accept)
        cancel.clicked.connect(dialog.reject)
        if dialog.exec_() == QDialog.Accepted:
            try:
                self.library.save_local(record.profile, replace(remote, profile=record.profile))
                self.window._refresh_material_profiles()
                self.refresh()
                self.message.setText('Local changes rebased. Select the local row and Publish to submit them.')
            except LibraryError as exc:
                self.message.setText(str(exc))

    def adopt(self):
        kind, record, name = self.selected()
        if kind is None:
            return
        if QMessageBox.question(self, 'Use material revision',
            'Use this material for the project and clear generated predictions for recalculation?') != QMessageBox.Yes:
            return
        self.window.project_material_records = [r for r in self.window.project_material_records
            if record is None or (r.id != record.id and r.profile.name != record.profile.name)]
        if record:
            self.window.project_material_records.append(record)
            self.window.project_material_names[record.id] = name
        self.window._refresh_material_profiles()
        self.window.refresh_count_time_material_items(name)
        self.window.clear_prediction_generated_values()
        self.message.setText('Material selected. Regenerate predictions to recalculate.')
        self.refresh()

    def reject(self):
        if self._task is None:
            super().reject()

    def closeEvent(self, event):
        if self._task is not None:
            event.ignore()
        else:
            super().closeEvent(event)
