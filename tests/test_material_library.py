import base64
from dataclasses import replace
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
import zipfile
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PyQt5.QtWidgets import QApplication, QDialog, QMessageBox, QTableWidget, QPushButton, QComboBox
from diffraction.acquisition import AcquisitionObservation, fit_material_acquisition_profile
from diffraction.material_library import (MaterialRecord, MaterialLibrary, LibraryError,
    PublishConflict, RepositoryConfig, GitHubMaterials, CredentialStore, atomic_json, checked_profile)
from diffraction.material_manager import MaterialManager, AuthorisePublishing

def profile(name='Alloy', exposure=10):
    return fit_material_acquisition_profile(name, [AcquisitionObservation('run', 10, 8, exposure, 10, 1)], bank_scope='Bank 1')

class Response:
    def __init__(self, value): self.value = value
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def geturl(self): return 'https://api.github.com/repos/science/materials/contents/'
    def read(self, _): return json.dumps(self.value).encode()

class MaterialLibraryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'acquisition_materials.json'
        self.record = MaterialRecord.local(profile())
        self.config = RepositoryConfig('science/materials')

    def remote(self, record=None, sha='a'*40):
        r = record or self.record
        return {'encoding': 'base64', 'sha': sha, 'content': base64.b64encode(json.dumps(r.to_dict()).encode()).decode()}

    def test_legacy_migration_stable_ids_and_separate_layers(self):
        atomic_json(self.path, {'version': 2, 'profiles': [profile().to_dict()]})
        library = MaterialLibrary(self.path)
        local = next(iter(library.personal.values()))
        self.assertEqual(local.id, self.record.id)
        shared = replace(local, revision=1, base_sha='a'*40)
        library.install_shared([shared])
        edit = library.save_local(profile(exposure=20), shared)
        self.assertEqual(library.shared[edit.id].profile.observations[0].exposure_uamp, 10)
        self.assertEqual(MaterialLibrary(self.path).personal[edit.id].profile.observations[0].exposure_uamp, 20)
        snapshot = replace(shared, revision=0, profile=profile(exposure=5))
        self.assertEqual(library.active([snapshot])[0]['Alloy'].observations[0].exposure_uamp, 5)
        library.discard_local(edit.id)
        self.assertEqual(library.active()[0]['Alloy'].observations[0].exposure_uamp, 10)

    def test_profile_validation_and_schema_rejection(self):
        for field, value in [('schema_version', 99), ('log_scale', float('nan')), ('mu_per_mm', 'NaN'), ('exposure_unit', 'hours')]:
            data = profile().to_dict(); data[field] = value
            with self.subTest(field=field), self.assertRaises(LibraryError): checked_profile(data, publish=True)
        data = profile().to_dict(); data['observations'][0]['uncertainty'] = -2
        with self.assertRaises(LibraryError): checked_profile(data)
        child = profile().to_dict()
        data = dict(child, bank_scope='Both banks independently', bank_profiles=[child, child])
        with self.assertRaises(LibraryError): checked_profile(data, publish=True)
        atomic_json(self.path, {'version': 88})
        with self.assertRaises(LibraryError): MaterialLibrary(self.path)

    def test_new_publish_and_expected_sha_update_selected_profile_only(self):
        transport = Mock(side_effect=[HTTPError('url',404,'',{},None), Response({'content': {'sha':'b'*40}})])
        published = GitHubMaterials(self.config, transport).publish(self.record,'test-credential')
        self.assertEqual(published.revision,1)
        request = transport.call_args.args[0]
        self.assertTrue(request.full_url.endswith('/materials/'+self.record.id+'.json'))
        body=json.loads(request.data)
        self.assertNotIn('sha',body)
        self.assertNotIn('test-credential',json.dumps(body))
        base=replace(published,base_sha='b'*40)
        transport=Mock(side_effect=[Response(self.remote(published,'b'*40)),Response({'content':{'sha':'c'*40}})])
        updated=GitHubMaterials(self.config,transport).publish(base,'test-credential')
        self.assertEqual(updated.revision,2)
        self.assertEqual(json.loads(transport.call_args.args[0].data)['sha'],'b'*40)

    def test_conflicts_never_blindly_retry_or_overwrite(self):
        transport=Mock(return_value=Response(self.remote()))
        with self.assertRaises(PublishConflict): GitHubMaterials(self.config,transport).publish(self.record,'test-credential')
        self.assertEqual(transport.call_count,1)
        transport=Mock(side_effect=[Response(self.remote()),HTTPError('url',409,'',{},None)])
        with self.assertRaises(PublishConflict): GitHubMaterials(self.config,transport).publish(replace(self.record,base_sha='a'*40),'test-credential')
        self.assertEqual(transport.call_count,2)

    def test_auth_offline_invalid_data_and_recovery(self):
        for error in [HTTPError('url',401,'test-credential',{},None), HTTPError('url',403,'test-credential',{},None),TimeoutError('test-credential'),URLError('test-credential')]:
            with self.subTest(error=type(error).__name__):
                with self.assertRaises(LibraryError) as caught: GitHubMaterials(self.config,Mock(side_effect=error)).publish(self.record,'test-credential')
                self.assertNotIn('test-credential',str(caught.exception))
        for value in [[],{'encoding':'text','sha':'a'*40},self.remote()|{'sha':'bad'}]:
            with self.assertRaises(LibraryError): GitHubMaterials(self.config,Mock(return_value=Response(value))).get_record(self.record.id)

    def test_download_pins_commit_and_preserves_personal_edits(self):
        shared=replace(self.record,revision=2)
        transport=Mock(side_effect=[Response({'sha':'d'*40}),Response([{'name':self.record.id+'.json','type':'file'}]),Response(self.remote(shared))])
        records=GitHubMaterials(self.config,transport).download()
        urls=[call.args[0].full_url for call in transport.call_args_list]
        self.assertTrue(all('?ref='+'d'*40 in url for url in urls[1:]))
        library=MaterialLibrary(self.path)
        library.save_local(profile(exposure=20),self.record)
        library.install_shared(records)
        self.assertEqual(library.active()[0]['Alloy'].observations[0].exposure_uamp,20)
        transport=Mock(side_effect=[Response({'sha':'d'*40}),Response([123])])
        with self.assertRaises(LibraryError): GitHubMaterials(self.config,transport).download()

    def test_config_and_credentials_have_no_plaintext_fallback(self):
        with self.assertRaises(LibraryError): RepositoryConfig('RayZhang2024/SimSet').validate()
        backend=Mock();backend.get_password.return_value='test-credential';store=CredentialStore()
        with patch.object(store,'_backend',return_value=backend):
            self.assertEqual(store.get('science/materials'),'test-credential')
            store.set('science/materials','test-credential');store.delete('science/materials')
        backend.delete_password.assert_called_once()
        with patch.object(store,'_backend',side_effect=RuntimeError('test-credential')):
            with self.assertRaises(LibraryError) as caught:store.set('science/materials','test-credential')
        self.assertNotIn('test-credential',str(caught.exception));self.assertFalse(self.path.exists())

    def test_update_after_final_shared_file_deleted_returns_empty_library(self):
        transport=Mock(side_effect=[Response({'sha':'d'*40}),HTTPError('url',404,'',{},None)])
        self.assertEqual(GitHubMaterials(self.config,transport).download(),[])
        self.assertEqual(transport.call_count,2)

    def test_shared_delete_uses_sha_and_rejects_conflicts_or_auth_failures(self):
        shared=replace(self.record,revision=1,base_sha='a'*40)
        transport=Mock(side_effect=[Response(self.remote(shared)),Response({'content':None,'commit':{'sha':'c'*40}})])
        deleted=GitHubMaterials(self.config,transport).delete(shared,'test-credential')
        self.assertEqual(deleted.id,shared.id)
        request=transport.call_args.args[0]
        self.assertEqual(request.method,'DELETE')
        self.assertEqual(json.loads(request.data)['sha'],'a'*40)
        self.assertNotIn('test-credential',request.data.decode())
        for remote_sha in ['b'*40,None]:
            first=Response(self.remote(shared,remote_sha)) if remote_sha else HTTPError('url',404,'',{},None)
            transport=Mock(side_effect=[first])
            with self.assertRaises(PublishConflict):GitHubMaterials(self.config,transport).delete(shared,'test-credential')
            self.assertEqual(transport.call_count,1)
        for error in [HTTPError('url',409,'',{},None),HTTPError('url',401,'',{},None),HTTPError('url',403,'',{},None)]:
            transport=Mock(side_effect=[Response(self.remote(shared)),error])
            with self.assertRaises(LibraryError):GitHubMaterials(self.config,transport).delete(shared,'test-credential')
            self.assertEqual(transport.call_count,2)

    def test_cache_scope_and_saved_credential_adapter_across_instances(self):
        library=MaterialLibrary(self.path)
        atomic_json(library.config_path,self.config.to_dict());library.install_shared([replace(self.record,revision=1)])
        self.assertIn(self.record.id,MaterialLibrary(self.path).shared)
        atomic_json(library.config_path,RepositoryConfig('other/materials').to_dict())
        self.assertEqual(MaterialLibrary(self.path).shared,{})
        vault={};backend=Mock()
        backend.get_password.side_effect=lambda service,account:vault.get((service,account))
        backend.set_password.side_effect=lambda service,account,token:vault.update({(service,account):token})
        backend.delete_password.side_effect=lambda service,account:vault.pop((service,account))
        with patch.object(CredentialStore,'_backend',return_value=backend):
            CredentialStore().set('science/materials','test-credential')
            self.assertEqual(CredentialStore().get('science/materials'),'test-credential')
            CredentialStore().delete('science/materials')
            self.assertIsNone(CredentialStore().get('science/materials'))

class MaterialManagerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        from gui_app import MainWindow
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'personal.json'
        with patch.object(MainWindow,'material_acquisition_library_path',return_value=self.path):self.window=MainWindow(enable_3d=False)
        self.addCleanup(self.window.close);self.library=self.window.material_library
        self.record=self.library.save_local(profile());self.window._refresh_material_profiles()
        self.window.refresh_count_time_material_items('Alloy')
        atomic_json(self.library.config_path,RepositoryConfig('science/materials').to_dict())

    def wait(self,dialog):
        deadline=time.monotonic()+10
        while dialog._task is not None and time.monotonic()<deadline:self.app.processEvents();time.sleep(.01)
        self.assertIsNone(dialog._task)

    def select(self,dialog,kind):
        dialog.table.selectRow(next(i for i,(k,r,n) in enumerate(dialog.rows) if k==kind and r.id==self.record.id))

    def test_publish_prompt_remember_forget_and_reuse_without_prompt(self):
        published=replace(self.record,revision=1,base_sha='a'*40)
        credentials=Mock();credentials.get.return_value=None
        client=Mock();client.publish.return_value=published
        manager=MaterialManager(self.window,credentials=credentials,client_factory=lambda c:client)
        self.addCleanup(manager.close);self.select(manager,'Local');prompts=[]
        def authorise(dialog):prompts.append(True);dialog.token.setText('test-credential');return QDialog.Accepted
        with patch.object(AuthorisePublishing,'exec_',authorise),patch.object(QMessageBox,'question',return_value=QMessageBox.Yes):
            manager.publish();self.wait(manager)
            matching=[r for k,r,n in manager.rows if r is not None and r.id==self.record.id]
            self.assertEqual(len(matching),1)
            self.assertEqual(manager.selected()[0],'Shared')
            edited=self.library.save_local(profile(exposure=20),published)
            self.window._refresh_material_profiles()
            manager.refresh();self.select(manager,'Local')
            client.publish.return_value=replace(edited,revision=2,base_sha='b'*40)
            manager.publish();self.wait(manager)
        self.assertEqual(len(prompts),1)
        credentials.set.assert_called_once_with('science/materials','test-credential')
        self.assertIn('Published successfully',manager.message.text())
        for file in Path(self.temp.name).glob('*.json'):self.assertNotIn('test-credential',file.read_text())
        manager.forget();credentials.delete.assert_called_once();self.assertEqual(self.window._publishing_tokens,{})

    def test_cancel_failed_auth_and_local_work_preserved(self):
        credentials=Mock();credentials.get.return_value=None;client=Mock()
        client.publish.side_effect=LibraryError('GitHub rejected authorisation. Use Forget saved token.')
        manager=MaterialManager(self.window,credentials=credentials,client_factory=lambda c:client)
        self.addCleanup(manager.close);self.select(manager,'Local')
        with patch.object(AuthorisePublishing,'exec_',return_value=QDialog.Rejected):manager.publish()
        client.publish.assert_not_called()
        def authorise(dialog):dialog.token.setText('test-credential');return QDialog.Accepted
        with patch.object(AuthorisePublishing,'exec_',authorise),patch.object(QMessageBox,'question',return_value=QMessageBox.Yes):manager.publish();self.wait(manager)
        credentials.set.assert_not_called();self.assertIn('rejected',manager.message.text())
        self.assertEqual(self.library.personal[self.record.id].profile,profile())

    def test_project_snapshots_do_not_leak_and_same_name_alias_round_trip(self):
        older=replace(self.record,revision=1,profile=profile(exposure=5))
        self.window.project_material_records=[older];self.window._refresh_material_profiles()
        path=Path(self.temp.name)/'old.simsetup';self.window.save_project(path)
        self.library.save_local(profile(exposure=30),replace(self.record,revision=3));self.window.load_project(path)
        self.assertEqual(self.window.custom_acquisition_profiles['Alloy'].observations[0].exposure_uamp,5)
        self.window.save_local_material(profile('Other'))
        self.assertEqual(MaterialLibrary(self.path).personal[self.record.id].profile.observations[0].exposure_uamp,30)
        other=replace(MaterialRecord.local(profile()),id='00000000-0000-0000-0000-000000000001')
        self.library.install_shared([other]);self.window.project_material_records=[];self.window.project_material_names={}
        self.window._refresh_material_profiles();self.window.refresh_count_time_material_items()
        alias=next(n for n in self.window.custom_acquisition_profiles if '[' in n)
        self.window.count_time_material.setCurrentText(alias);self.window.save_project(path);self.window.load_project(path)
        self.assertEqual(self.window.count_time_material.currentText(),alias);self.assertIn(alias,self.window.custom_acquisition_profiles)

    def test_requested_labels_and_local_only_delete_confirmation(self):
        manager=MaterialManager(self.window,credentials=Mock(),client_factory=Mock())
        self.addCleanup(manager.close)
        for label in ('View / Edit','Delete','Update database'):self.assertIn(label,manager.buttons)
        for label in ('Edit / save locally','Discard local','Update library'):self.assertNotIn(label,manager.buttons)
        self.select(manager,'Local')
        with patch.object(QMessageBox,'question',return_value=QMessageBox.No) as confirm:manager.buttons['Delete'].click()
        confirm.assert_called_once()
        self.assertIn(self.record.id,self.library.personal)
        shared=replace(self.record,revision=1,base_sha='a'*40)
        self.library.install_shared([shared]);self.library.save_local(shared.profile,shared)
        manager.refresh();self.select(manager,'Shared')
        self.assertTrue(manager.buttons['Delete'].isEnabled())
        self.library.save_local(profile(exposure=20),shared);manager.refresh();self.select(manager,'Local')
        with patch.object(QMessageBox,'question',return_value=QMessageBox.Yes):manager.buttons['Delete'].click()
        self.assertNotIn(self.record.id,self.library.personal)
        self.assertIn(self.record.id,self.library.shared)

    def test_one_row_per_identity_retains_local_changes_and_name_conflicts(self):
        shared=replace(self.record,revision=1,base_sha='a'*40)
        self.library.install_shared([shared]);self.library.save_local(shared.profile,shared)
        manager=MaterialManager(self.window,credentials=Mock(),client_factory=Mock())
        self.addCleanup(manager.close);self.select(manager,'Shared')
        self.assertEqual(len([r for k,r,n in manager.rows if r and r.id==shared.id]),1)
        self.library.save_local(profile(exposure=20),shared)
        manager.refresh();self.assertEqual(manager.selected()[0],'Local')
        row=manager.table.currentRow()
        self.assertEqual(manager.table.item(row,3).text(),'Local changes')
        self.assertEqual(len([r for k,r,n in manager.rows if r and r.id==shared.id]),1)
        other=replace(shared,id='00000000-0000-0000-0000-000000000001')
        self.library.install_shared([shared,other]);manager.refresh()
        matching=[(i,r) for i,(k,r,n) in enumerate(manager.rows) if r and n=='Alloy']
        self.assertEqual(len(matching),2)
        self.assertTrue(all('Name conflict' in manager.table.item(i,3).text() for i,r in matching))
        self.assertEqual(manager.selected()[1].id,self.record.id)

    def test_database_edit_preserves_selected_planning_snapshot_and_results(self):
        self.window.clear_prediction_generated_values=Mock()
        self.window.save_local_material(profile(exposure=30), 'Alloy', self.record, select_for_plan=False)
        self.assertEqual(self.library.personal[self.record.id].profile.observations[0].exposure_uamp,30)
        self.assertEqual(self.window.count_time_material.currentText(),'Alloy')
        self.assertEqual(self.window.custom_acquisition_profiles['Alloy'].observations[0].exposure_uamp,10)
        self.window.clear_prediction_generated_values.assert_not_called()

    def test_manager_edit_uses_existing_editor_without_changing_project(self):
        manager=MaterialManager(self.window,credentials=Mock(),client_factory=Mock())
        self.addCleanup(manager.close);self.select(manager,'Local')
        self.window.show_error=Mock();self.window.clear_prediction_generated_values=Mock()
        def edit(dialog):
            table=dialog.findChild(QTableWidget,'calibrationMeasurements')
            table.item(0,3).setText('30')
            next(b for b in dialog.findChildren(QPushButton) if b.text()=='Save Material').click()
            self.assertEqual(float(table.item(0,3).text()),30)
            return QDialog.Rejected
        with patch.object(QDialog,'exec_',edit):manager.edit()
        self.window.show_error.assert_not_called()
        self.window.clear_prediction_generated_values.assert_not_called()
        self.assertEqual(self.window.count_time_material.currentText(),'Alloy')
        self.assertEqual(self.library.personal[self.record.id].profile.observations[0].exposure_uamp,30)
        self.assertEqual(self.window.custom_acquisition_profiles['Alloy'].observations[0].exposure_uamp,10)
        self.assertNotIn('Project snapshot',[kind for kind,_,_ in manager.rows])

    def test_shared_delete_confirmation_auth_conflict_and_project_preservation(self):
        shared=replace(self.record,revision=1,base_sha='a'*40)
        self.library.install_shared([shared]);self.library.save_local(shared.profile,shared)
        self.window._refresh_material_profiles();self.window.refresh_count_time_material_items('Alloy')
        credentials=Mock();credentials.get.return_value=None
        client=Mock();client.delete.return_value=shared
        manager=MaterialManager(self.window,credentials=credentials,client_factory=lambda c:client)
        self.addCleanup(manager.close);self.select(manager,'Shared')
        with patch.object(QMessageBox,'question',return_value=QMessageBox.No):manager.discard()
        client.delete.assert_not_called()
        with patch.object(QMessageBox,'question',return_value=QMessageBox.Yes),patch.object(AuthorisePublishing,'exec_',return_value=QDialog.Rejected):manager.discard()
        client.delete.assert_not_called()
        def authorise(dialog):dialog.token.setText('test-credential');return QDialog.Accepted
        client.delete.side_effect=PublishConflict('Update database before deleting.')
        with patch.object(QMessageBox,'question',return_value=QMessageBox.Yes),patch.object(AuthorisePublishing,'exec_',authorise):
            manager.discard();self.wait(manager)
        self.assertIn(shared.id,self.library.shared);self.assertIn('Update database',manager.message.text())
        client.delete.side_effect=None
        self.window.clear_prediction_generated_values=Mock()
        with patch.object(QMessageBox,'question',return_value=QMessageBox.Yes),patch.object(AuthorisePublishing,'exec_',authorise):
            manager.discard();self.wait(manager)
        self.assertNotIn(shared.id,self.library.shared);self.assertNotIn(shared.id,self.library.personal)
        self.window.clear_prediction_generated_values.assert_not_called()
        self.assertEqual(self.window.count_time_material.currentText(),'Alloy')
        path=Path(self.temp.name)/'deleted.simsetup';self.window.save_project(path);self.window.load_project(path)
        self.assertEqual(self.window.custom_acquisition_profiles['Alloy'].observations[0].exposure_uamp,10)
        credentials.set.assert_called_once_with('science/materials','test-credential')

    def test_no_builtins_or_editor_delete_and_legacy_project_keeps_reference_law(self):
        from gui_app import RIETVELD_COUNT_TIME_LAWS, enginx_rietveld_count_time_minutes
        self.assertTrue(all(self.window.count_time_material.findText(name)<0 for name in RIETVELD_COUNT_TIME_LAWS))
        manager=MaterialManager(self.window,credentials=Mock(),client_factory=Mock())
        self.addCleanup(manager.close)
        self.assertNotIn('Built-in',[kind for kind,_,_ in manager.rows])
        def inspect(dialog):
            self.assertNotIn('Delete Material',[button.text() for button in dialog.findChildren(QPushButton)])
            selector=next(c for c in dialog.findChildren(QComboBox) if c.count() and c.itemText(0)=='New calibrated material...')
            self.assertFalse(any('built-in' in selector.itemText(i) for i in range(selector.count())))
            return QDialog.Rejected
        with patch.object(QDialog,'exec_',inspect):self.window.open_material_acquisition_calibration_dialog(database_only=True,new_material=True)
        payload=self.window.build_project_payload();payload.pop('legacy_reference_materials');payload.pop('material_records')
        payload['acquisition_profiles']=[];payload['setup']['count_time_material']='Ni'
        path=Path(self.temp.name)/'legacy.simsetup'
        with zipfile.ZipFile(path,'w') as archive:archive.writestr('project.json',json.dumps(payload))
        self.library.save_local(profile('Ni'))
        self.window.load_project(path)
        legacy_choice=self.window.count_time_material.currentText()
        self.assertEqual(legacy_choice,'Ni [Legacy reference]')
        self.assertEqual(set(self.window.legacy_project_material_laws),{legacy_choice})
        expected=enginx_rietveld_count_time_minutes(25,8,'Ni')
        self.window.save_project(path)
        with patch.dict(RIETVELD_COUNT_TIME_LAWS,{'Ni':[1,1,1,1]}):self.window.load_project(path)
        self.assertAlmostEqual(enginx_rietveld_count_time_minutes(25,8,legacy_choice,reference_laws=self.window.legacy_project_material_laws),expected)

    def test_update_preserves_project_and_plan_selects_new_revision_then_resaves(self):
        shared=replace(self.record,revision=2,profile=profile(exposure=20),base_sha='b'*40)
        client=Mock();client.download.return_value=[shared]
        manager=MaterialManager(self.window,credentials=Mock(),client_factory=lambda c:client);self.addCleanup(manager.close)
        path=Path(self.temp.name)/'original.simsetup'
        self.window.save_project(path);self.window.load_project(path)
        self.window.clear_prediction_generated_values=Mock()
        manager.update_library();self.wait(manager)
        self.window.clear_prediction_generated_values.assert_not_called()
        self.assertEqual(self.window.custom_acquisition_profiles['Alloy'].observations[0].exposure_uamp,10)
        self.assertFalse(any(b.text() == 'Use selected in project' for b in manager.settings_buttons))
        self.assertFalse(hasattr(manager,'adopt'))
        self.assertNotIn('Project snapshot',[kind for kind,_,_ in manager.rows])
        newer=next(name for name,record in self.window.material_origins.items()
                   if record.revision==2 and record.id==self.record.id)
        self.window.count_time_material_proxy.setCurrentText(newer)
        self.assertEqual(self.window.count_time_material.currentText(),newer)
        self.assertEqual(self.window.custom_acquisition_profiles[newer].observations[0].exposure_uamp,20)
        path=Path(self.temp.name)/'changed.simsetup'
        self.window.save_project(path)
        self.window.load_project(path)
        self.assertEqual(self.window.count_time_material.currentText(),newer)
        self.assertEqual(self.window.custom_acquisition_profiles[newer].observations[0].exposure_uamp,20)

    def test_material_information_survives_project_save_and_load(self):
        record=replace(self.record,profile=replace(self.record.profile,material_info={'alloy_name':'IN718','notes':'Lot 42'},calibration_settings={'slit_distance_mm':-250.,'jaw_1_size_mm':'4 x 4'}))
        self.window.material_library.personal[record.id]=record
        self.window._refresh_material_profiles()
        self.window.refresh_count_time_material_items('Alloy')
        path=Path(self.temp.name)/'information.simsetup'
        self.window.save_project(path)
        self.window.load_project(path)
        self.assertEqual(self.window.custom_acquisition_profiles['Alloy'].material_info,record.profile.material_info)
        self.assertEqual(self.window.custom_acquisition_profiles['Alloy'].calibration_settings,record.profile.calibration_settings)

if __name__=='__main__':unittest.main()



