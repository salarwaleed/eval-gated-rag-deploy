# Cheap demo mode: no NAT gateway; tasks run in public subnets with public IPs.
# Plain HTTP unless certificate_arn is set.
#
# Deliberately NOT here: allowed_cidrs (your own address must never be
# committed; pass -var 'allowed_cidrs=["<address>/32"]' or use a git-ignored
# *.auto.tfvars), image, and the SSM parameter names.

enable_nat              = false
tasks_in_public_subnets = true
