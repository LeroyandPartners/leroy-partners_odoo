-- disable leroy partners api communication
UPDATE res_company
SET leroy_b2b_identifier = NULL,
    leroy_b2c_identifier = NULL;

DELETE FROM ir_config_parameter
WHERE key in (
    'leroy_partners_debt_collection.leroy_api_endpoint_url',
    'leroy_partners_debt_collection.leroy_api_username',
    'leroy_partners_debt_collection.leroy_api_password'
);