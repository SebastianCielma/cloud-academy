variable "aws_region" {
  type = string
}
variable "lab_id" {
  type = string
}
variable "allowed_ssh_cidr" {
  type = string
}
variable "student_public_key" {
  type = string
}
variable "instance_type" {
  type    = string
  default = "t3.small"
}
