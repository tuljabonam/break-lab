import copy
import unittest
from breaklab.core import compare_specs, compare_recordings


def spec():
    return {"openapi":"3.0.3", "paths":{"/items":{"get":{"responses":{"200":{"content":{"application/json":{"schema":{"type":"object","properties":{"name":{"type":"string"}, "count":{"type":"integer"}}}}}}}}}}}


class ContractTests(unittest.TestCase):
    def test_identical_spec(self):
        self.assertEqual([],compare_specs(spec(),spec()))

    def test_path_removed(self):
        new=spec()
        del new['paths']['/items']
        self.assertEqual('path.removed',compare_specs(spec(),new)[0]['code'])

    def test_operation_removed(self):
        new=spec()
        del new['paths']['/items']['get']
        self.assertEqual('operation.removed',compare_specs(spec(),new)[0]['code'])

    def test_required_parameter(self):
        new=spec()
        new['paths']['/items']['get']['parameters']=[{'in':'query','name':'region','required':True}]
        self.assertIn('parameter.new_required',{x['code'] for x in compare_specs(spec(),new)})

    def test_type_change(self):
        new=spec()
        new['paths']['/items']['get']['responses']['200']['content']['application/json']['schema']['properties']['name']['type']='number'
        self.assertIn('schema.type_changed',{x['code'] for x in compare_specs(spec(),new)})

    def test_removed_property(self):
        new=spec()
        del new['paths']['/items']['get']['responses']['200']['content']['application/json']['schema']['properties']['name']
        self.assertIn('response.property_removed',{x['code'] for x in compare_specs(spec(),new)})

    def test_local_refs(self):
        old,new=spec(),spec()
        for obj in (old,new):
            obj['components']={'schemas':{'Result':{'type':'object','properties':{'id':{'type':'string'}}}}}
            obj['paths']['/items']['get']['responses']['200']['content']['application/json']['schema']={'$ref':'#/components/schemas/Result'}
        new['components']['schemas']['Result']['properties']['id']['type']='integer'
        self.assertIn('schema.type_changed',{x['code'] for x in compare_specs(old,new)})

    def test_bad_spec(self):
        with self.assertRaises(ValueError):
            compare_specs({},spec())

    def test_recorded_pagination(self):
        captures=[{'id':'case','old':{'status':200,'body':{'items':[1,2],'trace':'a'}},'new':{'status':200,'body':{'items':[1],'trace':'b'}}}]
        result=compare_recordings(captures,[{'path':'trace','reason':'Ephemeral trace ID'}])
        self.assertIn('behavior.list_length_changed',{x['code'] for x in result})
        self.assertFalse(any(x['location'].endswith('trace') for x in result))

    def test_ignored_fields_require_justification(self):
        with self.assertRaises(ValueError):
            compare_recordings([],[{'path':'trace','reason':''}])

    def test_status_change(self):
        x=[{'id':'x','old':{'status':200,'body':{}},'new':{'status':400,'body':{}}}]
        self.assertIn('behavior.status_changed',{i['code'] for i in compare_recordings(x)})

    def test_added_response_field_is_info(self):
        x=[{'id':'x','old':{'status':200,'body':{'x':1}},'new':{'status':200,'body':{'x':1,'y':2}}}]
        self.assertEqual('info',compare_recordings(x)[0]['severity'])
