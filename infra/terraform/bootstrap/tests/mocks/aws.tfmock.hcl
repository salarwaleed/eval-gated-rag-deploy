# Shared mock values for every test in bootstrap/tests. The mock provider makes
# no AWS call and needs no credentials. 123456789012 is the account id AWS
# uses in its own documentation, not a real account.

mock_data "aws_caller_identity" {
  defaults = {
    account_id = "123456789012"
  }
}
