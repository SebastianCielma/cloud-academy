data "aws_vpc" "default" {
  default = true
}
data "aws_subnets" "default" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default.id]
  }
  filter {
    name   = "default-for-az"
    values = ["true"]
  }
}
data "aws_ami" "ubuntu" {
  most_recent = true
  owners      = ["099720109477"]
  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd*/ubuntu-noble-24.04-amd64-server-*"]
  }
  filter {
    name   = "architecture"
    values = ["x86_64"]
  }
  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }
}
resource "aws_key_pair" "student" {
  key_name_prefix = "linuxlab-${var.lab_id}-"
  public_key      = var.student_public_key
}
resource "aws_security_group" "lab" {
  name_prefix = "linuxlab-${var.lab_id}-"
  description = "Linux troubleshooting lab SSH restricted"
  vpc_id      = data.aws_vpc.default.id
  ingress {
    description = "SSH access from instructor/student network"
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = [var.allowed_ssh_cidr]

  }
  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]

  }
  tags = {
    Project = "LinuxTroubleshootingLab", Lab = var.lab_id
  }
}
resource "aws_instance" "lab" {
  ami                         = data.aws_ami.ubuntu.id
  instance_type               = var.instance_type
  subnet_id                   = sort(data.aws_subnets.default.ids)[0]
  vpc_security_group_ids      = [aws_security_group.lab.id]
  associate_public_ip_address = true
  key_name                    = aws_key_pair.student.key_name
  metadata_options {
    http_endpoint = "enabled"
    http_tokens   = "required"
  }
  root_block_device {
    volume_size = 16
    volume_type = "gp3"
    encrypted   = true
  }
  tags = {
    Name                = "linuxlab-${var.lab_id}"
    Project             = "LinuxTroubleshootingLab"
    Lab                 = var.lab_id
    AutoDestroyRequired = "true"

  }
  lifecycle {
    precondition {
      condition     = can(cidrnetmask(var.allowed_ssh_cidr)) && var.allowed_ssh_cidr != "0.0.0.0/0"
      error_message = "Use a restricted IPv4 CIDR (not 0.0.0.0/0)."

    }

  }
}
output "public_ip" {
  value = aws_instance.lab.public_ip
}
output "instance_id" {
  value = aws_instance.lab.id
}
output "ssh_command" {
  value = "ssh -i <STUDENT_PRIVATE_KEY> ubuntu@${aws_instance.lab.public_ip}"
}
